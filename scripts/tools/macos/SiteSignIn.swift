// A single, ephemeral first-party sign-in. No access to Safari or other browser profiles.
// Only the button below can hand this window's named session back to its parent app.
// Arguments: the interface language, then the site ("hanime1", "hanimeone" or "dlsite").
import AppKit
import WebKit

let language = CommandLine.arguments.dropFirst().first ?? "en"
func text(_ en: String, _ zh: String, _ ja: String) -> String {
    switch language {
    case "zh": return zh
    case "ja": return ja
    default: return en
    }
}

/// Which pages the window may show, and which cookies it hands back once the site let the user in.
struct Site {
    let login: URL
    let hosts: Set<String>  // the main page never leaves them
    let domains: Set<String>  // whose cookies are looked at
    let keeps: (String) -> Bool  // by name; any other cookie stays in the window
    let signedIn: (URL) -> Bool  // the page the site shows after a sign-in
}

/// Hanime1 at one of its addresses. The session cookie lasts about two hours. Also return Laravel's long-lived
/// remember_web_* cookie when the site issues one. Never any other cookie.
func hanime(_ host: String) -> Site {
    Site(login: URL(string: "https://\(host)/login")!, hosts: [host], domains: [host, "." + host],
         keeps: { $0 == "hanime1_session" || $0.hasPrefix("remember_web_") }, signedIn: { $0.path != "/login" })
}

let sites = [
    "hanime1": hanime("hanime1.me"),
    "hanimeone": hanime("hanimeone.me"),
    // DLsite Play's own way in: DLsite's sign-in page, then back to Play. One cookie of dlsite.com holds it.
    "dlsite": Site(login: URL(string: "https://play.dlsite.com/login/")!,
                   hosts: ["play.dlsite.com", "www.dlsite.com", "login.dlsite.com"],
                   domains: ["dlsite.com", ".dlsite.com"], keeps: { $0 == "__DLsite_SID" },
                   signedIn: { $0.host == "play.dlsite.com" && !$0.path.hasPrefix("/login") })
]

final class SignIn: NSObject, NSApplicationDelegate, WKNavigationDelegate, NSWindowDelegate {
    private let site: Site
    private var window: NSWindow!
    private var web: WKWebView!
    private var hint: NSTextField!
    private var done: NSButton!
    private var instructions: String {
        text("Sign in on the site, then press Done.", "请在原站完成登录和验证，再点「完成登录」。",
             "サイトでログインと認証を済ませ、完了を押してください。")
    }

    init(_ site: Site) { self.site = site }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let edit = NSMenu(title: text("Edit", "编辑", "編集"))
        for (key, label, action) in [
            ("x", text("Cut", "剪切", "カット"), "cut:"),
            ("c", text("Copy", "复制", "コピー"), "copy:"),
            ("v", text("Paste", "粘贴", "ペースト"), "paste:"),
            ("a", text("Select All", "全选", "すべて選択"), "selectAll:")
        ] {
            edit.addItem(withTitle: label, action: NSSelectorFromString(action), keyEquivalent: key)
        }
        menu.addItem(withTitle: "IwaraTool", action: nil, keyEquivalent: "").submenu = NSMenu(title: "IwaraTool")
        menu.addItem(withTitle: edit.title, action: nil, keyEquivalent: "").submenu = edit
        NSApp.mainMenu = menu
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 780, height: 720),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
        window.title = "IwaraTool  ·  https://\(site.login.host!)"
        window.delegate = self
        window.minSize = NSSize(width: 480, height: 430)
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.mediaTypesRequiringUserActionForPlayback = .all
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.translatesAutoresizingMaskIntoConstraints = false
        hint = NSTextField(wrappingLabelWithString: instructions)
        hint.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        done = NSButton(title: text("Done", "完成登录", "完了"), target: self, action: #selector(finish))
        done.bezelStyle = .rounded
        let cancel = NSButton(title: text("Cancel", "取消", "キャンセル"), target: self, action: #selector(closeWindow))
        // Escape belongs to the site's verification dialog. Only an explicit click cancels sign-in.
        let back = NSButton(title: text("Reload login", "重开登录页", "ログインを再読込"), target: self, action: #selector(load))
        let bar = NSStackView(views: [hint, back, cancel, done])
        bar.translatesAutoresizingMaskIntoConstraints = false
        bar.orientation = .horizontal
        bar.spacing = 10
        let view = window.contentView!
        view.addSubview(bar)
        view.addSubview(web)
        NSLayoutConstraint.activate([
            bar.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 16),
            bar.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16),
            bar.topAnchor.constraint(equalTo: view.topAnchor, constant: 12),
            web.topAnchor.constraint(equalTo: bar.bottomAnchor, constant: 12),
            web.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            web.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            web.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        load()
    }

    @objc func load() {
        hint.stringValue = instructions
        web.load(URLRequest(url: site.login))
    }
    @objc func closeWindow() { window.close() }
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }

    private func trusted(_ url: URL?) -> Bool {
        guard let url = url, let host = url.host else { return false }
        return url.scheme == "https" && site.hosts.contains(host) && (url.port ?? 443) == 443
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        // Verification widgets can use subframes. Never replace the sign-in page with another site.
        if action.targetFrame?.isMainFrame != false, let url = action.request.url,
           (trusted(url) && url.path == "/auth/google") || url.scheme == "https" && !trusted(url) {
            // Google refuses embedded windows; other services' pages do not belong in this one either.
            hint.stringValue = text(
                "Use your e-mail and password here. For Google and other services, sign in using your browser and choose Import session in the app.",
                "此窗口请用邮箱和密码。使用 Google 等第三方账号时，请在浏览器登录后回应用选「导入会话」。",
                "ここではメールアドレスとパスワードを使用してください。Google などの場合はブラウザーでログインし、アプリで「セッション取り込み」を選んでください。")
            decisionHandler(.cancel)
            return
        }
        guard let frame = action.targetFrame else { decisionHandler(.cancel); return }
        decisionHandler(!frame.isMainFrame || trusted(action.request.url) ? .allow : .cancel)
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        hint.stringValue = text("Check your connection or proxy, then reload the login page.",
            "登录页无法加载，请检查网络或代理设置，再重开登录页。",
            "接続またはプロキシ設定を確認し、ログインページを再読込してください。")
    }

    @objc func finish() {
        guard let page = web.url, trusted(page), site.signedIn(page), !web.isLoading else {
            hint.stringValue = text("Finish signing in first.", "请先完成原站登录。", "先にログインしてください。")
            return
        }
        done.isEnabled = false
        web.configuration.websiteDataStore.httpCookieStore.getAllCookies { [weak self] cookies in
            guard let self = self else { return }
            let login = cookies.filter {
                self.site.keeps($0.name) && self.site.domains.contains($0.domain) && $0.path == "/" && !$0.value.isEmpty
            }
            guard !login.isEmpty else {
                self.hint.stringValue = text("No session found.", "未找到登录会话，请重试。", "ログイン情報が見つかりません。")
                self.done.isEnabled = true
                return
            }
            let pairs = login.sorted { $0.name < $1.name }.map { "\($0.name)=\($0.value)" }
            FileHandle.standardOutput.write(Data(pairs.joined(separator: "; ").utf8))
            self.closeWindow()
        }
    }
}

guard isatty(STDOUT_FILENO) == 0, CommandLine.arguments.count == 3,
      let site = sites[CommandLine.arguments[2]] else { exit(2) }
let app = NSApplication.shared
let delegate = SignIn(site)
app.setActivationPolicy(.accessory)
app.delegate = delegate
app.run()
