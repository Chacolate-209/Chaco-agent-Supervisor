package com.example.ai_receiver.data.workbench;

import android.content.Context;

import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.data.RepositoryCallback;
import com.example.ai_receiver.data.RepositorySupport;

/** Entry point for agent-workbench roles, runs, and asynchronous messages. */
public final class WorkbenchRepository {
    private final WorkbenchApi api;

    public WorkbenchRepository(Context context) {
        api = ApiClient.createService(context, WorkbenchApi.class);
    }

    public void loadProfiles(RepositoryCallback<WorkbenchModels.ProfilesResponse> callback) {
        RepositorySupport.enqueue(api.listProfiles(), callback);
    }

    public void loadRuns(String agentId, String conversationId, int limit, RepositoryCallback<WorkbenchModels.RunsResponse> callback) {
        RepositorySupport.enqueue(api.listRuns(agentId, conversationId, limit), callback);
    }

    public void sendMessage(String agentId, String message, String conversationId, RepositoryCallback<WorkbenchModels.RunResponse> callback) {
        RepositorySupport.enqueue(api.createRun(new WorkbenchModels.RunRequest(agentId, message, conversationId)), callback);
    }

    public void loadRun(String runId, RepositoryCallback<WorkbenchModels.RunResponse> callback) {
        RepositorySupport.enqueue(api.getRun(runId), callback);
    }

    public void stopRun(String runId, RepositoryCallback<WorkbenchModels.StopResponse> callback) {
        RepositorySupport.enqueue(
                api.stopRun(runId, java.util.Collections.singletonMap("reason", "user_requested")),
                callback
        );
    }

    public void loadConversations(String agentId, RepositoryCallback<WorkbenchModels.ConversationsResponse> callback) {
        RepositorySupport.enqueue(api.listConversations(agentId, 60), callback);
    }
}
