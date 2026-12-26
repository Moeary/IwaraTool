package __PACKAGE__

import android.annotation.SuppressLint
import android.app.Activity
import android.app.Application
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/** Which pages the window may show, and which cookies it hands back once the site let the user in. */
private class Site(
    val login: String,
    val hosts: Set<String>, // the main page never leaves them
    val cookies: String, // the address whose cookies are looked at
    val keeps: (String) -> Boolean, // by name; any other cookie stays in the window
    val signedIn: (Uri) -> Boolean // the page the site shows after a sign-in
)

/**
 * Hanime1 at one of its addresses. The session cookie lasts about two hours. Also return Laravel's long-lived
 * remember_web_* cookie when the site issues one. Never any other cookie.
 */
private fun hanime(host: String) = Site("https://$host/login", setOf(host), "https://$host/",
    { it == "hanime1_session" || it.startsWith("remember_web_") },
    { it.path?.trimEnd('/') != "/login" })

private val SITES = mapOf(
    "hanime1" to hanime("hanime1.me"),
    "hanimeone" to hanime("hanimeone.me"),
    // DLsite Play's own way in: DLsite's sign-in page, then back to Play. One cookie of dlsite.com holds it.
    "dlsite" to Site("https://play.dlsite.com/login/",
        setOf("play.dlsite.com", "www.dlsite.com", "login.dlsite.com"), "https://play.dlsite.com/",
        { it == "__DLsite_SID" },
        { it.host == "play.dlsite.com" && it.path?.startsWith("/login") != true })
)

/** A private activity in its own process. Never use another WebView's cookie store. */
class SiteSignInActivity : Activity() {
    companion object {
        private var isolated = false
    }

    private lateinit var site: Site
    private var web: WebView? = null
    private var cookies: CookieManager? = null
    private lateinit var hint: TextView
    private lateinit var done: Button

    private fun text(en: String, zh: String, ja: String) = when (intent.getStringExtra("language")) {
        "zh" -> zh
        "ja" -> ja
        else -> en
    }

    private fun trusted(uri: Uri) = uri.scheme == "https" && uri.encodedAuthority in site.hosts
    private fun canFinish(url: String?): Boolean {
        val uri = Uri.parse(url.orEmpty())
        return trusted(uri) && site.signedIn(uri)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        val chosen = SITES[intent.getStringExtra("site")]
        if (chosen == null || Build.VERSION.SDK_INT < 28 || callingPackage != packageName ||
            Application.getProcessName() != "$packageName:site_login") {
            unavailable()
            return
        }
        site = chosen
        try {
            if (!isolated) {
                WebView.setDataDirectorySuffix("site_login")
                isolated = true
            }
            buildWindow()
        } catch (_: RuntimeException) {
            // Refuse to run with the default WebView data directory.
            unavailable()
        }
    }

    private fun unavailable() {
        setResult(RESULT_FIRST_USER)
        finish()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun buildWindow() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            fitsSystemWindows = true
        }
        val bar = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        val pad = (8 * resources.displayMetrics.density).toInt()
        hint = TextView(this).apply {
            setPadding(pad, pad, pad, pad)
            text = Uri.parse(site.login).host
        }
        bar.addView(hint, LinearLayout.LayoutParams(0, -2, 1f))
        bar.addView(Button(this).apply {
            text = this@SiteSignInActivity.text("Cancel", "取消", "キャンセル")
            setOnClickListener { finish() }
        })
        done = Button(this).apply {
            text = this@SiteSignInActivity.text("Done", "完成登录", "完了")
            isEnabled = false
            setOnClickListener { accept() }
        }
        bar.addView(done)
        root.addView(bar, LinearLayout.LayoutParams(-1, -2))

        val view = WebView(this)
        web = view
        view.settings.apply {
            javaScriptEnabled = true // required by the site's interactive sign-in
            domStorageEnabled = true
            allowContentAccess = false
            allowFileAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            mediaPlaybackRequiresUserGesture = true
            cacheMode = WebSettings.LOAD_NO_CACHE
        }
        view.isSaveEnabled = false
        view.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (!request.isForMainFrame) return false // verification widgets
                val url = request.url
                if (!trusted(url) || url.path?.trimEnd('/') == "/auth/google") {
                    // Google refuses embedded windows; other services' pages do not belong in this one either.
                    hint.text = text(
                        "Use your e-mail and password here. For Google and other services, sign in using your browser and choose Import session in the app.",
                        "此处请用邮箱和密码。使用 Google 等第三方账号时，请在浏览器登录后回应用选「导入会话」。",
                        "ここではメールアドレスとパスワードを使用してください。Google などの場合はブラウザーでログインし、アプリで「セッション取り込み」を選んでください。"
                    )
                    return true
                }
                return false
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
                done.isEnabled = false
                if (!trusted(Uri.parse(url.orEmpty()))) {
                    view.stopLoading()
                    unavailable()
                }
            }

            override fun onPageFinished(view: WebView, url: String?) {
                done.isEnabled = canFinish(url) && canFinish(view.url)
            }
        }
        root.addView(view, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
        val jar = CookieManager.getInstance()
        cookies = jar
        jar.setAcceptCookie(true)
        // This is the isolated sign-in process only. Start clean even after an interrupted login.
        WebStorage.getInstance().deleteAllData()
        jar.removeAllCookies { if (!isFinishing && !isDestroyed) view.loadUrl(site.login) }
    }

    private fun accept() {
        if (!canFinish(web?.url)) return
        val value = cookies?.getCookie(site.cookies).orEmpty().split(';')
            .map { it.trim() }
            .filter { site.keeps(it.substringBefore('=')) && it.substringAfter('=', "").isNotEmpty() }
            .joinToString("; ")
        if (value.isEmpty()) {
            hint.text = text("Sign in first", "请先登录", "ログインしてください")
            return
        }
        setResult(RESULT_OK, Intent().putExtra("session", value))
        finish()
    }

    override fun onDestroy() {
        web?.apply {
            stopLoading()
            (parent as? LinearLayout)?.removeView(this)
            clearHistory()
            clearCache(true)
            destroy()
        }
        web = null
        cookies?.let { jar ->
            jar.removeAllCookies { jar.flush() }
            WebStorage.getInstance().deleteAllData()
        }
        super.onDestroy()
    }
}
