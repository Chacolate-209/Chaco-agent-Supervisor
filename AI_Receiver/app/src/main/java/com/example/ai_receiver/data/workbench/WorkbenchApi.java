package com.example.ai_receiver.data.workbench;

import java.util.Map;

import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.GET;
import retrofit2.http.POST;
import retrofit2.http.Path;
import retrofit2.http.Query;

/** Typed contract for the mobile subset of the agent workbench API. */
interface WorkbenchApi {
    @GET("/api/agent-workbench/profiles")
    Call<WorkbenchModels.ProfilesResponse> listProfiles();

    @GET("/api/agent-workbench/runs")
    Call<WorkbenchModels.RunsResponse> listRuns(
            @Query("agent_id") String agentId,
            @Query("conversation_id") String conversationId,
            @Query("limit") int limit
    );

    @POST("/api/agent-workbench/runs")
    Call<WorkbenchModels.RunResponse> createRun(@Body WorkbenchModels.RunRequest request);

    @GET("/api/agent-workbench/runs/{run_id}")
    Call<WorkbenchModels.RunResponse> getRun(@Path("run_id") String runId);

    @POST("/api/agent-workbench/runs/{run_id}/stop")
    Call<WorkbenchModels.StopResponse> stopRun(@Path("run_id") String runId, @Body Map<String, Object> body);

    @GET("/api/agent-workbench/conversations")
    Call<WorkbenchModels.ConversationsResponse> listConversations(
            @Query("agent_id") String agentId,
            @Query("limit") int limit
    );
}
