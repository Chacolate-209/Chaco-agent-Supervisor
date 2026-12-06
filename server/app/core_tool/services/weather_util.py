import os
from datetime import datetime

import requests
from dotenv import load_dotenv
load_dotenv()

BASE_URL = 'http://api.openweathermap.org/data/2.5/weather'


def _get_amap_key() -> str:
    return (
        os.getenv("AMAP_WEATHER_KEY")
        or os.getenv("AMAP_SERVICE_KEY")
        or os.getenv("GAODE_WEATHER_KEY")
        or os.getenv("GAODE_API_KEY")
        or os.getenv("AMAP_KEY")
        or ""
    ).strip()


def _get_weather_city() -> str:
    return (
        os.getenv("AMAP_CITY_CODE")
        or os.getenv("GAODE_CITY_CODE")
        or os.getenv("CITY_CODE")
        or os.getenv("AMAP_CITY")
        or os.getenv("CITY")
        or ""
    ).strip()


def _get_amap_today_forecast():
    key = _get_amap_key()
    city = _get_weather_city()
    if not key or not city:
        return []

    try:
        response = requests.get(
            "https://restapi.amap.com/v3/weather/weatherInfo",
            params={
                "key": key,
                "city": city,
                "extensions": "all",
                "output": "JSON",
            },
            timeout=8,
        )
        if response.status_code != 200:
            return []
        payload = response.json()
        if str(payload.get("status")) != "1":
            return []
        forecasts = payload.get("forecasts") or []
        if not isinstance(forecasts, list) or not forecasts:
            return []
        root = forecasts[0] if isinstance(forecasts[0], dict) else {}
        casts = root.get("casts") or []
        if not isinstance(casts, list) or not casts:
            return []

        today = datetime.now().strftime("%Y-%m-%d")
        cast = next(
            (
                item for item in casts
                if isinstance(item, dict) and str(item.get("date") or "").strip() == today
            ),
            casts[0],
        )
        if not isinstance(cast, dict):
            return []
        return [
            {
                "日期": str(cast.get("date") or ""),
                "城市": str(root.get("city") or city),
                "白天天气": str(cast.get("dayweather") or ""),
                "夜间天气": str(cast.get("nightweather") or ""),
                "白天温度": str(cast.get("daytemp") or ""),
                "夜间温度": str(cast.get("nighttemp") or ""),
                "白天风向": str(cast.get("daywind") or ""),
                "夜间风向": str(cast.get("nightwind") or ""),
                "白天风力": str(cast.get("daypower") or ""),
                "夜间风力": str(cast.get("nightpower") or ""),
                "发布时间": str(root.get("reporttime") or ""),
                "来源": "amap",
            }
        ]
    except Exception as e:
        print(f"高德天气获取失败: {e}")
        return []


def get_weather():
    KEY=os.getenv("WEATHER_API_KEY")
    city=os.getenv("CITY")
    url = f"{BASE_URL}?q={city}&appid={KEY}&units=metric&lang=zh_cn"

    # 请求天气信息
    response = requests.get(url)
    print(response)
    # 如果请求成功
    if response.status_code == 200:
        data = response.json()
        weather = {
            'city': city,
            'temperature': data['main']['temp'],
            'weather': data['weather'][0]['description'],
            'humidity': data['main']['humidity'],
            'wind_speed': data['wind']['speed'],
        }
    return weather


def get_today_forecast():
    amap_forecast = _get_amap_today_forecast()
    if amap_forecast:
        return amap_forecast

    base_url = "http://api.openweathermap.org/data/2.5/forecast"
    KEY = os.getenv("WEATHER_API_KEY")

    city = os.getenv("CITY")
    if not KEY or not city:
        return []
    url = f"{base_url}?q={city}&appid={KEY}&units=metric&lang=zh_cn"
    response = requests.get(url, timeout=8)

    if response.status_code == 200:
        data = response.json()
        today_forecast = []
        # 获取当前日期的字符串（格式：YYYY-MM-DD）
        current_date = datetime.now().strftime('%Y-%m-%d')
        # 遍历每个预报项，筛选出当天的数据
        for entry in data['list']:
            # 转换时间戳为日期字符串
            forecast_date = datetime.utcfromtimestamp(entry['dt']).strftime('%Y-%m-%d')
            # 只保留当天的预报
            if forecast_date == current_date:
                today_forecast.append({
                    '时间': entry['dt_txt'],
                    '温度': entry['main']['temp'],
                    '天气': entry['weather'][0]['description'],
                    '湿度': entry['main']['humidity'],
                    '风速': entry['wind']['speed'],
                })
        return today_forecast
    else:
        return []

