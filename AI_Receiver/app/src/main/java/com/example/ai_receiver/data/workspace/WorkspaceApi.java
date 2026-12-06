package com.example.ai_receiver.data.workspace;

import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.GET;
import retrofit2.http.POST;
import retrofit2.http.Query;

/** Typed metadata contract for mobile-visible workspace operations. */
interface WorkspaceApi {
    @GET("/api/workspace/mobile/overview")
    Call<WorkspaceModels.OverviewResponse> getOverview();

    @GET("/api/workspace/mobile/files")
    Call<WorkspaceModels.FileListResponse> listFiles(
            @Query("scope") String scope,
            @Query("dir") String directory,
            @Query("limit") int limit,
            @Query("search") String search
    );

    @POST("/api/workspace/mobile/archive")
    Call<WorkspaceModels.MutationResponse> archive(@Body WorkspaceModels.ArchiveRequest request);
}
