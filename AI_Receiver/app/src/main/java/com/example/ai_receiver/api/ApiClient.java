package com.example.ai_receiver.api;
import android.content.Context;
import android.util.Log;
import com.example.ai_receiver.network.ServerSettings;

import com.example.ai_receiver.message.ChatRequest;
import com.example.ai_receiver.message.ChatResponse;
import java.io.IOException;
import java.util.concurrent.TimeUnit;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;
public class ApiClient {
    private static final String TAG = "ApiClient";

    // 增加超时时间常量
    private static final int CONNECT_TIMEOUT = 30; // 连接超时时间，单位秒
    private static final int READ_TIMEOUT = 60;    // 读取超时时间，单位秒
    private static final int WRITE_TIMEOUT = 60;   // 写入超时时间，单位秒
    private static final int TRANSFER_TIMEOUT = 3600; // 文件传输最长一小时

    // Legacy endpoints resolve below /api/connect/; absolute Retrofit paths resolve from the same server root.
    public static String getBaseUrlFromPreferences(Context context) {
        return ServerSettings.getConnectUrl(context);
    }

    private static OkHttpClient buildClient(Context context, int readTimeoutSeconds) {
        return buildClient(context, readTimeoutSeconds, WRITE_TIMEOUT);
    }

    private static OkHttpClient buildClient(Context context, int readTimeoutSeconds, int writeTimeoutSeconds) {
        return new OkHttpClient.Builder()
                .connectTimeout(CONNECT_TIMEOUT, TimeUnit.SECONDS)
                .readTimeout(readTimeoutSeconds, TimeUnit.SECONDS)
                .writeTimeout(writeTimeoutSeconds, TimeUnit.SECONDS)
                .addInterceptor(chain -> {
                    Request original = chain.request();
                    if ("unconfigured.invalid".equals(original.url().host())) {
                        throw new java.net.UnknownHostException("请先在设置中填写主机地址");
                    }
                    String configuredUrl = ServerSettings.getConnectUrl(context);
                    okhttp3.HttpUrl current = okhttp3.HttpUrl.get(configuredUrl);
                    if (!current.scheme().equals(original.url().scheme())
                            || !current.host().equals(original.url().host()) || current.port() != original.url().port()) {
                        throw new IOException("主机地址已更改，请重试");
                    }
                    Request.Builder request = original.newBuilder();
                    if (original.url().encodedPath().startsWith("/api/life/")) {
                        String token = ServerSettings.getLifeIngestToken(context, configuredUrl);
                        if (!token.isEmpty()) {
                            request.header("Authorization", "Bearer " + token);
                        }
                    }

                    long startedAt = System.nanoTime();
                    try {
                        Response response = chain.proceed(request.build());
                        Log.d(TAG, original.method() + " " + original.url().encodedPath()
                                + " -> " + response.code()
                                + " (" + TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startedAt) + " ms)");
                        return response;
                    } catch (IOException exception) {
                        Log.w(TAG, original.method() + " " + original.url().encodedPath() + " failed", exception);
                        throw exception;
                    }
                })
                .build();
    }

    // 获取 ApiService 实例
    public static ApiService getApiService(Context context) {
        return createService(context, ApiService.class);
    }

    /**
     * Creates a typed service using the shared endpoint, token interceptor, timeout and logging policy.
     * New repositories must use this instead of creating Retrofit in a screen.
     */
    public static <T> T createService(Context context, Class<T> serviceClass) {
        String baseUrl = getBaseUrlFromPreferences(context);
        Retrofit retrofit = new Retrofit.Builder()
                .baseUrl(baseUrl)
                .client(buildClient(context.getApplicationContext(), READ_TIMEOUT))
                .addConverterFactory(GsonConverterFactory.create())
                .build();
        return retrofit.create(serviceClass);
    }

    /** ApiService with longer read timeout for streaming warehouse downloads. */
    public static ApiService getDownloadApiService(Context context) {
        String baseUrl = getBaseUrlFromPreferences(context);
        Retrofit retrofit = new Retrofit.Builder()
                .baseUrl(baseUrl)
                .client(buildClient(context.getApplicationContext(), TRANSFER_TIMEOUT, TRANSFER_TIMEOUT))
                .addConverterFactory(GsonConverterFactory.create())
                .build();
        return retrofit.create(ApiService.class);
    }

    /** Streaming upload/download service for large files. */
    public static ApiService getTransferApiService(Context context) {
        String baseUrl = getBaseUrlFromPreferences(context);
        Retrofit retrofit = new Retrofit.Builder()
                .baseUrl(baseUrl)
                .client(buildClient(context.getApplicationContext(), TRANSFER_TIMEOUT, TRANSFER_TIMEOUT))
                .addConverterFactory(GsonConverterFactory.create())
                .build();
        return retrofit.create(ApiService.class);
    }

    // 发送聊天消息
    public static void sendMessage(Context context, ChatRequest request, Callback<ResponseBody> callback) {
        ApiService apiService = getApiService(context);  // 获取 ApiService 实例
        Call<ResponseBody> call = apiService.sendMessage(request);
        call.enqueue(callback);
    }
}
