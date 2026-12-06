package com.example.ai_receiver.data.life;

import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.PATCH;
import retrofit2.http.POST;
import retrofit2.http.Path;
import retrofit2.http.Query;

/** Typed contract for the mobile life/timeline endpoints. */
interface LifeApi {
    @GET("/api/life/timeline")
    Call<LifeModels.TimelineResponse> getTimeline(
            @Query("date") String date,
            @Query("start_date") String startDate,
            @Query("end_date") String endDate,
            @Query("detail") String detail
    );

    @POST("/api/life/timeline")
    Call<LifeModels.TimelineMutationResponse> createTimelineNode(
            @Body LifeModels.TimelineNodeRequest request
    );

    @PATCH("/api/life/timeline/{item_id}")
    Call<LifeModels.TimelineMutationResponse> updateTimelineNode(
            @Path("item_id") String itemId,
            @Body LifeModels.TimelineNodeRequest request
    );

    @DELETE("/api/life/timeline/{item_id}")
    Call<LifeModels.TimelineMutationResponse> deleteTimelineNode(
            @Path("item_id") String itemId,
            @Query("date") String date
    );
}
