import json
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def translate(text, key, region="", provider="Azure"):
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if provider == "Google":
        url = "https://translation.googleapis.com/language/translate/v2"
        headers["X-Goog-Api-Key"] = key
        body = {"q": text, "source": "ja", "target": "zh-CN", "format": "text"}
    elif provider == "Azure":
        url = "https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&from=ja&to=zh-Hans"
        headers["Ocp-Apim-Subscription-Key"] = key
        if region and region.lower() != "global":
            headers["Ocp-Apim-Subscription-Region"] = region
        body = [{"Text": text}]
    else:
        raise ValueError("未知翻译服务")
    request = Request(url, data=json.dumps(body, ensure_ascii=False).encode(), headers=headers)
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
            if provider == "Google":
                return unescape(result["data"]["translations"][0]["translatedText"])
            return result[0]["translations"][0]["text"]
    except HTTPError as exc:
        if provider == "Google":
            hint = {400: "请检查 Google Cloud API 密钥。", 403: "请检查项目结算、Cloud Translation API 启用状态和密钥限制。",
                    429: "翻译配额已达上限。"}.get(exc.code, "请检查网络并稍后重试。")
            raise RuntimeError(f"Google 返回 {exc.code}。{hint}") from exc
        reason = {
            401: "请检查 Translator 密钥及其资源区域。",
            403: "请检查 F0 剩余额度和资源访问权限。",
            429: "已达到 API 限额，请稍后重试并查看资源用量。"
        }.get(exc.code, "请稍后重试。")
        raise RuntimeError(f"Azure 翻译请求失败（{exc.code}）。{reason}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"无法连接 {provider}，请检查公司网络或代理。") from exc
