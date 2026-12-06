package com.example.ai_receiver.data;

/** Java-friendly asynchronous callback for repository operations. */
public interface RepositoryCallback<T> {
    void onComplete(ApiResult<T> result);
}
