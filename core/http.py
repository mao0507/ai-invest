"""所有外部連線的唯一出口：逾時、錯誤訊息、快取都在這裡處理。"""
import re
import threading
import time

import requests


class ApiError(Exception):
    """可以直接顯示給使用者看的錯誤。訊息不含金鑰。"""


_cache: dict = {}
_lock = threading.Lock()
_MAX_ITEMS = 500
_SECRET = re.compile(r"((?:apikey|token|key)=)[^&\s'\"]+", re.I)

_STATUS = {
    400: "請求格式不正確，可能是代碼或參數有誤",
    401: "金鑰無效或未填寫",
    402: "目前的方案沒有這項資料的權限，需要升級方案",
    403: "沒有權限，可能是方案不含這項資料",
    404: "找不到資料或網址已變更",
    429: "已超過使用次數上限，請稍後再試",
}


def mask(text: str) -> str:
    return _SECRET.sub(r"\1***", str(text))


def clear_cache():
    with _lock:
        _cache.clear()


def request(service, method, url, *, params=None, headers=None, body=None, timeout=30):
    try:
        r = requests.request(method, url, params=params, headers=headers, json=body, timeout=timeout)
    except requests.Timeout:
        raise ApiError(f"{service}：連線逾時，請稍後再試") from None
    except requests.RequestException as e:
        raise ApiError(f"{service}：無法連線（{type(e).__name__}）") from None
    if r.status_code != 200:
        why = _STATUS.get(r.status_code, "服務暫時無法使用" if r.status_code >= 500 else "請求失敗")
        detail = mask(r.text)[:200].strip()
        raise ApiError(f"{service}：{why}（{r.status_code}）{'｜' + detail if detail else ''}")
    return r


def cached_get(service, url, params, ttl=1800, as_text=False, check=None):
    """GET 並快取，避免切換頁面時重複扣 API 次數。
    check 用來檢查內容，丟出 ApiError 時不會存入快取。"""
    key = (url, tuple(sorted((k, str(v)) for k, v in params.items())), as_text)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    r = request(service, "GET", url, params=params)
    if as_text:
        data = r.text
    else:
        try:
            data = r.json()
        except ValueError:
            raise ApiError(f"{service}：回傳的不是 JSON 資料") from None
    if check:
        check(data)
    with _lock:
        if len(_cache) >= _MAX_ITEMS:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (now + ttl, data)
    return data
