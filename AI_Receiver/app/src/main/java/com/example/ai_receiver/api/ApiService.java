package com.example.ai_receiver.api;

import com.example.ai_receiver.message.ChatRequest;
import com.example.ai_receiver.message.ChatResponse;
import com.google.gson.JsonObject;

import java.util.List;
import java.util.Map;

import okhttp3.MultipartBody;
import okhttp3.RequestBody;
import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.Multipart;
import retrofit2.http.POST;
import retrofit2.http.PUT;
import retrofit2.http.Part;
import retrofit2.http.Path;
import retrofit2.http.Query;
import retrofit2.http.Streaming;

public interface ApiService {

    // 发送聊天消息接口（统一到 /api/chat）
    @POST("/api/chat/sendMessage")
    Call<ResponseBody> sendMessage(@Body ChatRequest request);
    // 会话同步：列表、历史、清空（手机不再维护本地聊天日志）
    @GET("/api/chat/conversations")
    Call<ResponseBody> getChatConversations(
            @Query("client_type") String clientType,
            @Query("limit") int limit
    );

    @GET("/api/chat/history")
    Call<ResponseBody> getChatHistory(@Query("conversation_id") String conversationId);

    @POST("/api/chat/conversation/{conversation_id}/clear")
    Call<ResponseBody> clearChatConversation(@Path("conversation_id") String conversationId);

    // 新建会话时选择电脑端工作区目录
    @GET("/api/agent/workspace/browse")
    Call<ResponseBody> browseWorkspaceDirectories(@Query("path") String path);

    @PUT("/api/agent/conversations/{conversation_id}/workspace/")
    Call<ResponseBody> setConversationWorkspace(
            @Path("conversation_id") String conversationId,
            @Body Map<String, String> body
    );

    // 生活事件：截图/图片上传（主机 OCR + 日结整理）— 通用材料唯一写入入口
    @Multipart
    @POST("/api/life/ingest")
    Call<ResponseBody> ingestLifeImages(
            @Part List<MultipartBody.Part> files,
            @Part("source") RequestBody source,
            @Part("client_batch_id") RequestBody clientBatchId,
            @Part("event_date") RequestBody eventDate
    );

    @GET("/api/life/status")
    Call<ResponseBody> getLifeStatus(@Query("date") String date);

    @GET("/api/life/batches/{batch_id}")
    Call<ResponseBody> getLifeBatchStatus(
            @Path("batch_id") String batchId,
            @Query("date") String date
    );

    /** Plain text life note (JSON). */
    @POST("/api/life/ingest")
    Call<ResponseBody> ingestLifeText(@Body Map<String, Object> body);

    /** Timeline day or range. Prefer text_preview on list (full text only with detail=1). */
    @GET("/api/life/timeline")
    Call<ResponseBody> getLifeTimeline(
            @Query("date") String date,
            @Query("start_date") String startDate,
            @Query("end_date") String endDate,
            @Query("detail") String detail
    );

    @GET("/api/life/timeline/badges")
    Call<ResponseBody> getLifeTimelineBadges(
            @Query("start_date") String startDate,
            @Query("end_date") String endDate
    );

    @GET("/api/life/timeline/{item_id}")
    Call<ResponseBody> getLifeTimelineNode(
            @Path("item_id") String itemId,
            @Query("date") String date
    );

    @POST("/api/life/timeline")
    Call<ResponseBody> createLifeTimelineNode(@Body Map<String, Object> body);

    @retrofit2.http.PUT("/api/life/timeline/{item_id}")
    Call<ResponseBody> updateLifeTimelineNodePut(
            @Path("item_id") String itemId,
            @Body Map<String, Object> body
    );

    @retrofit2.http.PATCH("/api/life/timeline/{item_id}")
    Call<ResponseBody> updateLifeTimelineNode(
            @Path("item_id") String itemId,
            @Body Map<String, Object> body
    );

    @DELETE("/api/life/timeline/{item_id}")
    Call<ResponseBody> deleteLifeTimelineNode(
            @Path("item_id") String itemId,
            @Query("date") String date
    );

    // 获取每日账目记录
    @GET("account/daily-records")
    Call<Map<String, Object>> getDailyAccountRecords(@Query("date") String date);

    // 获取账目统计数据
    @GET("account/statistics")
    Call<Map<String, Object>> getAccountStatistics(@Query("start_date") String startDate, @Query("end_date") String endDate);

    @GET("thresholds")
    Call<Map<String, Object>> getThresholds();
    
    @POST("thresholds")
    Call<Map<String, Object>> saveThresholds(@Body Map<String, Object> thresholds);

    // 获取当天的日报数据
    @GET("getDailyReport")
    Call<Map<String, Object>> getDailyReport(@Query("date") String date);

    // 删除账目数据
    @DELETE("deleteAccountData/{id}")
    Call<ResponseBody> deleteAccountData(@Path("id") int id);
    

    // 添加保存日程跟踪记录的接口
    @POST("save_schedule_tracking")
    Call<ResponseBody> saveScheduleTracking(@Body Map<String, Object> trackingData);

    // 日程看板：今天 / 未来 / 已过期，带上次唤醒结果
    @GET("schedules/overview")
    Call<Map<String, Object>> getScheduleOverview();

    @POST("schedule/{id}/complete")
    Call<Map<String, Object>> completeSchedule(@Path("id") String id);

    @POST("schedule/{id}/cancel")
    Call<Map<String, Object>> cancelSchedule(@Path("id") String id);

    @POST("schedule/{id}/retry")
    Call<Map<String, Object>> retrySchedule(@Path("id") String id);

    // 添加保存日程的接口
    @POST("receive_data")
    Call<JsonObject> saveSchedule(@Body JsonObject scheduleData);

    // 文件上传和下载接口（绝对路径：BASE_URL 常为 .../api/connect/）
    @Multipart
    @POST("/api/workspace/mobile/upload")
    Call<ResponseBody> uploadMobileFile(@Part MultipartBody.Part file, @Part("destination") RequestBody destination);

    // 文件管理 - 列表、统计、按路径下载（任意类型含 zip）
    @Streaming
    @GET("/api/workspace/mobile/download")
    Call<ResponseBody> downloadWorkspaceFile(@Query("path") String path, @Query("ticket") String ticket);

    @POST("/api/workspace/mobile/download-authorize")
    Call<ResponseBody> authorizeWorkspaceDownload(@Body Map<String, String> body);

    @GET("/api/workspace/mobile/overview")
    Call<ResponseBody> getMobileWorkspaceOverview();

    @POST("/api/workspace/mobile/archive")
    Call<ResponseBody> archiveMobileWorkspaceFile(@Body Map<String, String> body);

    @GET("/api/workspace/mobile/files")
    Call<ResponseBody> getMobileWorkspaceFiles(
            @Query("scope") String scope,
            @Query("dir") String dir,
            @Query("limit") int limit,
            @Query("search") String search
    );
    // 智能体工作台 - 手机端只负责选择角色和对话
    @GET("/api/agent-workbench/profiles")
    Call<ResponseBody> listAgentWorkbenchProfiles();

    @GET("/api/agent-workbench/runs")
    Call<ResponseBody> listAgentWorkbenchRuns(
            @Query("agent_id") String agentId,
            @Query("conversation_id") String conversationId,
            @Query("limit") int limit
    );

    @POST("/api/agent-workbench/runs")
    Call<ResponseBody> createAgentWorkbenchRun(@Body Map<String, Object> body);

    @GET("/api/agent-workbench/runs/{run_id}")
    Call<ResponseBody> getAgentWorkbenchRun(@Path("run_id") String runId);
}
