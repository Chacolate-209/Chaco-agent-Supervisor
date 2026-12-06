package com.example.ai_receiver.network;

import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.util.Locale;

import javax.net.ssl.SSLException;

import retrofit2.Response;

/** User-safe descriptions for common failures from the Chaco server. */
public final class NetworkError {
    private NetworkError() {
    }

    public static String fromResponse(Response<?> response) {
        if (response == null) {
            return "服务器没有返回响应";
        }
        switch (response.code()) {
            case 400: return "请求参数不正确，请检查填写内容";
            case 401: return "服务器拒绝访问，请检查生活数据访问令牌";
            case 403: return "当前设备没有访问该功能的权限";
            case 404: return "服务器未提供此功能，请检查服务版本和地址";
            case 408: return "请求超时，请稍后重试";
            case 413: return "上传内容过大，请减少文件数量或大小";
            case 429: return "请求过于频繁，请稍后重试";
            default:
                if (response.code() >= 500) {
                    return "服务器暂时异常，请稍后重试";
                }
                return String.format(Locale.ROOT, "请求失败（HTTP %d）", response.code());
        }
    }

    public static String fromThrowable(Throwable throwable) {
        if (throwable instanceof SocketTimeoutException) {
            return "连接服务器超时，请检查网络后重试";
        }
        if (throwable instanceof UnknownHostException || throwable instanceof ConnectException) {
            return "无法连接服务器，请检查服务器地址和网络";
        }
        if (throwable instanceof SSLException) {
            return "服务器的 HTTPS 证书无法验证";
        }
        return "网络请求失败，请稍后重试";
    }
}
