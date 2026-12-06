package com.example.ai_receiver.data;

import androidx.annotation.NonNull;

import com.example.ai_receiver.network.NetworkError;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** Converts Retrofit's transport callbacks into the app's stable repository result. */
public final class RepositorySupport {
    private RepositorySupport() {
    }

    public static <T> void enqueue(Call<T> call, RepositoryCallback<T> callback) {
        call.enqueue(new Callback<T>() {
            @Override
            public void onResponse(@NonNull Call<T> request, @NonNull Response<T> response) {
                if (response.isSuccessful() && response.body() != null) {
                    if (response.body() instanceof ServerPayload
                            && !((ServerPayload) response.body()).isServerSuccess()) {
                        callback.onComplete(ApiResult.failure(
                                "服务器未能完成该操作，请稍后重试",
                                response.code(),
                                null
                        ));
                        return;
                    }
                    callback.onComplete(ApiResult.success(response.body()));
                    return;
                }
                callback.onComplete(ApiResult.failure(
                        NetworkError.fromResponse(response),
                        response.code(),
                        null
                ));
            }

            @Override
            public void onFailure(@NonNull Call<T> request, @NonNull Throwable throwable) {
                callback.onComplete(ApiResult.failure(
                        NetworkError.fromThrowable(throwable),
                        0,
                        throwable
                ));
            }
        });
    }
}
