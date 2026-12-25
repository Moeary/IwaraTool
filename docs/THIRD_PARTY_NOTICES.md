# Third-party notices

## Flet Secure Storage

The native clients use [flet-secure-storage 1.1.3](https://github.com/flet-dev/flet/tree/main/sdk/python/packages/flet-secure-storage)
for optional on-device Hanime1 sign-in. This package is distributed under the
[Apache License 2.0](https://github.com/flet-dev/flet/blob/main/sdk/python/packages/flet-secure-storage/LICENSE).

## curl_cffi

API and page requests go through [curl_cffi 0.16.3](https://github.com/lexiforest/curl_cffi), distributed under the
[MIT License](https://github.com/lexiforest/curl_cffi/blob/main/LICENSE). Its binary builds contain
[curl-impersonate](https://github.com/lexiforest/curl-impersonate) (libcurl and the libraries it is built with),
whose licenses are in that repository.

## LoveIwara localized Iwara tag dictionary

IwaraTool bundles the localized tag dictionary used by LoveIwara for search
suggestions and multilingual matching at
`app/data/tag_translations/loveiwara_iwara_tags_localized.json`. On first run,
the file is expanded to `data/tag_translations/`; an existing user cache is
kept and is never replaced by the bundled copy. The application can refresh
the cache from:

- Source repository: <https://github.com/FoxSensei001/LoveIwara>
- Source file: <https://github.com/FoxSensei001/LoveIwara/blob/master/tool/data/iwara_tags/iwara_tags_localized.json>
- License: <https://github.com/FoxSensei001/LoveIwara/blob/master/LICENSE>

Copyright (c) 2024 i_iwara.

The source project distributes this component under the MIT License. The
following notice is retained for the component used by IwaraTool:

> MIT License
>
> Copyright (c) 2024 i_iwara
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.
