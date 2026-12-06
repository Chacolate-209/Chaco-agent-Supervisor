package com.example.ai_receiver.data.workspace;

import android.content.Context;

import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.data.RepositoryCallback;
import com.example.ai_receiver.data.RepositorySupport;

/** Entry point for workspace metadata; binary upload/download stays in the file transport layer. */
public final class WorkspaceRepository {
    private final WorkspaceApi api;

    public WorkspaceRepository(Context context) {
        api = ApiClient.createService(context, WorkspaceApi.class);
    }

    public void loadOverview(RepositoryCallback<WorkspaceModels.OverviewResponse> callback) {
        RepositorySupport.enqueue(api.getOverview(), callback);
    }

    public void listFiles(String scope, String directory, int limit, String search, RepositoryCallback<WorkspaceModels.FileListResponse> callback) {
        RepositorySupport.enqueue(api.listFiles(scope, directory, limit, search), callback);
    }

    public void archive(String path, RepositoryCallback<WorkspaceModels.MutationResponse> callback) {
        RepositorySupport.enqueue(api.archive(new WorkspaceModels.ArchiveRequest(path)), callback);
    }
}
