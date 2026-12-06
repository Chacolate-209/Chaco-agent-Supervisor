package com.example.ai_receiver.adapter;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.BitmapDrawable;
import android.os.Bundle;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ImageSpan;
import android.util.Log;
import android.util.LruCache;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.graphics.Typeface;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.RecyclerView;

import com.example.ai_receiver.MainActivity;
import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.network.NetworkError;
import com.example.ai_receiver.message.ChatMessage;
import com.example.ai_receiver.ui.schedule.ScheduleTrackerFragment;
import com.example.ai_receiver.api.ApiService;
import com.example.ai_receiver.utils.AvatarStore;
import com.example.ai_receiver.utils.TimeFormats;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

public class ChatAdapter extends RecyclerView.Adapter<RecyclerView.ViewHolder> {
    private List<ChatMessage> messages = new ArrayList<>();

    // 支持两种标记:
    // 1) [:key:filename:] 2) [:key:]
    private static final Pattern STICKER_PATTERN = Pattern.compile("\\[:([\\w]+)(?::([\\w.\\-]+))?:\\]");
    private static final String STICKER_ASSET_DIR = "stickers";
    // 贴纸 Bitmap 缓存（最多 30 张）
    private static final LruCache<String, Bitmap> stickerCache = new LruCache<>(30);
    // 贴纸索引：key -> 文件列表（用于 [:key:] 随机挑图）
    private static final Map<String, List<String>> stickerFilesByKey = new HashMap<>();
    private static boolean stickerIndexLoaded = false;
    private static final Random STICKER_RANDOM = new Random();
    private static final int STICKER_SIZE_DP = 56;

    // 视图类型常量
    private static final int VIEW_TYPE_USER = 1;
    private static final int VIEW_TYPE_AI = 2;
    private static final int VIEW_TYPE_TRACK_BUTTON = 3;
    private static final int VIEW_TYPE_ACKNOWLEDGE_BUTTON = 4;
    private static final int VIEW_TYPE_HIDDEN = 5;  // 添加隐藏视图类型

    private static int dpToPx(Context context, int dp) {
        float density = context.getResources().getDisplayMetrics().density;
        return Math.round(dp * density);
    }

    private static String sanitizeText(String text, String role) {
        if (text == null) {
            return "";
        }

        String output = text;
        if ("user".equals(role)) {
            if (output.startsWith("我: ")) {
                output = output.substring(3);
            } else if (output.startsWith("我：")) {
                output = output.substring(2).trim();
            }
        } else if (!"system".equals(role)) {
            if (output.startsWith("Chaco: ")) {
                output = output.substring(7);
            } else if (output.startsWith("Chaco：")) {
                output = output.substring(6).trim();
            }
        }

        return output;
    }

    /**
     * 从 assets/stickers/ 加载贴纸 Bitmap，带 LruCache 缓存
     */
    private static Bitmap loadSticker(Context context, String filename) {
        Bitmap cached = stickerCache.get(filename);
        if (cached != null) return cached;
        try {
            InputStream is = context.getAssets().open("stickers/" + filename);
            Bitmap bmp = BitmapFactory.decodeStream(is);
            is.close();
            if (bmp != null) {
                stickerCache.put(filename, bmp);
            }
            return bmp;
        } catch (IOException e) {
            Log.w("ChatAdapter", "贴纸加载失败: " + filename);
            return null;
        }
    }

    private static String extractStickerKey(String filename) {
        int dot = filename.lastIndexOf('.');
        String stem = dot > 0 ? filename.substring(0, dot) : filename;
        int underscore = stem.lastIndexOf('_');
        return underscore > 0 ? stem.substring(0, underscore) : stem;
    }

    private static synchronized void ensureStickerIndex(Context context) {
        if (stickerIndexLoaded) return;

        stickerFilesByKey.clear();
        try {
            String[] filenames = context.getAssets().list(STICKER_ASSET_DIR);
            if (filenames != null) {
                for (String filename : filenames) {
                    if (filename == null || filename.isEmpty()) continue;
                    String lower = filename.toLowerCase(Locale.ROOT);
                    if (!lower.endsWith(".png")
                            && !lower.endsWith(".jpg")
                            && !lower.endsWith(".jpeg")
                            && !lower.endsWith(".webp")) {
                        continue;
                    }

                    String key = extractStickerKey(filename);
                    if (key.isEmpty()) continue;
                    stickerFilesByKey.computeIfAbsent(key, ignored -> new ArrayList<>()).add(filename);
                }
            }

            for (List<String> files : stickerFilesByKey.values()) {
                Collections.sort(files);
            }

            // 兼容历史 key（曾用 confuse，现统一为 confused）
            if (stickerFilesByKey.containsKey("confused") && !stickerFilesByKey.containsKey("confuse")) {
                stickerFilesByKey.put("confuse", stickerFilesByKey.get("confused"));
            }
        } catch (IOException e) {
            Log.w("ChatAdapter", "贴纸索引加载失败", e);
        } finally {
            stickerIndexLoaded = true;
        }
    }

    private static String resolveStickerFilename(Context context, String key, String explicitFilename) {
        if (explicitFilename != null && !explicitFilename.isEmpty()) {
            return explicitFilename;
        }

        ensureStickerIndex(context);
        List<String> files = stickerFilesByKey.get(key);
        if ((files == null || files.isEmpty()) && "confuse".equals(key)) {
            files = stickerFilesByKey.get("confused");
        }
        if (files == null || files.isEmpty()) {
            return null;
        }
        return files.get(STICKER_RANDOM.nextInt(files.size()));
    }

    private static void addPlainTextView(
            LinearLayout container,
            String text,
            int textColor,
            int textSizeSp,
            boolean withTopMargin
    ) {
        String content = text == null ? "" : text.trim();
        if (content.isEmpty()) return;

        Context ctx = container.getContext();
        TextView tv = new TextView(ctx);
        tv.setText(content);
        tv.setTextSize(textSizeSp);
        tv.setTextColor(textColor);
        tv.setLineSpacing(dpToPx(ctx, 4), 1.2f);

        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
        if (withTopMargin) {
            params.topMargin = dpToPx(ctx, 4);
        }
        tv.setLayoutParams(params);
        container.addView(tv);
    }

    private static Bitmap scaleStickerBitmap(Bitmap bitmap, int maxSizePx) {
        if (bitmap == null || maxSizePx <= 0) {
            return bitmap;
        }
        if (bitmap.getWidth() <= 0 || bitmap.getHeight() <= 0) {
            return bitmap;
        }

        float scale = Math.min(
                (float) maxSizePx / bitmap.getWidth(),
                (float) maxSizePx / bitmap.getHeight()
        );
        int width = Math.max(1, Math.round(bitmap.getWidth() * scale));
        int height = Math.max(1, Math.round(bitmap.getHeight() * scale));
        if (width == bitmap.getWidth() && height == bitmap.getHeight()) {
            return bitmap;
        }
        return Bitmap.createScaledBitmap(bitmap, width, height, true);
    }

    /**
     * 将含贴纸标记的文本拆分后添加到容器：文字段 → TextView，图片段 → ImageView
     * 布局效果：贴纸靠右浮动，文字在左侧（通过 FrameLayout 模拟 float）
     */
    private static void addTextWithStickers(LinearLayout container, String text, int textColor, int textSizeSp) {
        Context ctx = container.getContext();
        Matcher matcher = STICKER_PATTERN.matcher(text);
        if (matcher.find()) {
            SpannableStringBuilder builder = new SpannableStringBuilder();
            int inlineStickerSizePx = dpToPx(ctx, STICKER_SIZE_DP);
            int inlineLastEnd = 0;

            do {
                if (matcher.start() > inlineLastEnd) {
                    builder.append(text, inlineLastEnd, matcher.start());
                }

                String key = matcher.group(1);
                String explicitFilename = matcher.group(2);
                String filename = resolveStickerFilename(ctx, key, explicitFilename);
                Bitmap stickerBmp = filename == null ? null : loadSticker(ctx, filename);
                if (stickerBmp == null && explicitFilename != null && !explicitFilename.isEmpty()) {
                    String fallback = resolveStickerFilename(ctx, key, null);
                    if (fallback != null && !fallback.equals(explicitFilename)) {
                        stickerBmp = loadSticker(ctx, fallback);
                    }
                }

                if (stickerBmp == null) {
                    builder.append(matcher.group(0));
                } else {
                    Bitmap scaledBitmap = scaleStickerBitmap(stickerBmp, inlineStickerSizePx);
                    BitmapDrawable drawable = new BitmapDrawable(ctx.getResources(), scaledBitmap);
                    drawable.setBounds(0, 0, scaledBitmap.getWidth(), scaledBitmap.getHeight());

                    int spanStart = builder.length();
                    builder.append("\uFFFC");
                    builder.setSpan(
                            new ImageSpan(drawable, ImageSpan.ALIGN_BOTTOM),
                            spanStart,
                            builder.length(),
                            Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
                    );
                }

                inlineLastEnd = matcher.end();
            } while (matcher.find());

            if (inlineLastEnd < text.length()) {
                builder.append(text, inlineLastEnd, text.length());
            }

            TextView tv = new TextView(ctx);
            tv.setText(builder);
            tv.setTextSize(textSizeSp);
            tv.setTextColor(textColor);
            tv.setLineSpacing(dpToPx(ctx, 4), 1.2f);

            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
            );
            if (container.getChildCount() > 0) {
                params.topMargin = dpToPx(ctx, 6);
            }
            tv.setLayoutParams(params);
            container.addView(tv);
            return;
        }
        int lastEnd = 0;
        boolean matchedAnyStickerMarker = false;
        int stickerSizePx = dpToPx(ctx, STICKER_SIZE_DP);

        while (matcher.find()) {
            matchedAnyStickerMarker = true;
            // 贴纸前面的文字
            String before = text.substring(lastEnd, matcher.start()).trim();
            String key = matcher.group(1);
            String explicitFilename = matcher.group(2);
            lastEnd = matcher.end();

            String filename = resolveStickerFilename(ctx, key, explicitFilename);
            Bitmap stickerBmp = filename == null ? null : loadSticker(ctx, filename);
            if (stickerBmp == null && explicitFilename != null && !explicitFilename.isEmpty()) {
                // 显式文件失效时，尝试按 key 回退随机一张
                String fallback = resolveStickerFilename(ctx, key, null);
                if (fallback != null && !fallback.equals(explicitFilename)) {
                    stickerBmp = loadSticker(ctx, fallback);
                }
            }
            if (stickerBmp == null) {
                // 图片加载失败，不吞掉文本
                String fallbackText = before.isEmpty() ? matcher.group(0) : (before + " " + matcher.group(0));
                addPlainTextView(container, fallbackText, textColor, textSizeSp, true);
                continue;
            }

            // 用 FrameLayout 实现：右侧贴纸 + 左侧文字
            FrameLayout frame = new FrameLayout(ctx);
            LinearLayout.LayoutParams frameParams = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
            );
            frameParams.topMargin = dpToPx(ctx, 4);
            frame.setLayoutParams(frameParams);

            // 贴纸 ImageView（右上角）
            ImageView stickerView = new ImageView(ctx);
            stickerView.setImageBitmap(stickerBmp);
            stickerView.setScaleType(ImageView.ScaleType.FIT_CENTER);
            FrameLayout.LayoutParams stickerParams = new FrameLayout.LayoutParams(
                    stickerSizePx, stickerSizePx
            );
            stickerParams.gravity = Gravity.END | Gravity.TOP;
            stickerView.setLayoutParams(stickerParams);

            // 文字 TextView（左侧，右边留出贴纸宽度 + 间距）
            if (!before.isEmpty()) {
                TextView tv = new TextView(ctx);
                tv.setText(before);
                tv.setTextSize(textSizeSp);
                tv.setTextColor(textColor);
                tv.setLineSpacing(dpToPx(ctx, 4), 1.2f);
                FrameLayout.LayoutParams tvParams = new FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT
                );
                tvParams.gravity = Gravity.START | Gravity.TOP;
                tvParams.setMarginEnd(stickerSizePx + dpToPx(ctx, 12));
                tv.setLayoutParams(tvParams);
                frame.addView(tv);
            }

            frame.addView(stickerView);
            container.addView(frame);
        }

        // 贴纸之后剩余的文字
        if (lastEnd < text.length()) {
            String remaining = text.substring(lastEnd).trim();
            addPlainTextView(container, remaining, textColor, textSizeSp, lastEnd > 0);
        }

        // 如果没有任何贴纸匹配（纯文字），走这里
        if (!matchedAnyStickerMarker) {
            addPlainTextView(container, text, textColor, textSizeSp, false);
        }
    }

    /**
     * 检查文本中是否包含贴纸标记
     */
    private static boolean hasStickers(String text) {
        return text != null && STICKER_PATTERN.matcher(text).find();
    }

    @Override
    public int getItemViewType(int position) {
        ChatMessage message = messages.get(position);
        // 检查是否是用户消息（通过检查是否有role字段且为user）
        try {
            // 使用反射检查是否有getRole方法
            java.lang.reflect.Method getRoleMethod = message.getClass().getMethod("getRole");
            if (getRoleMethod != null) {
                String role = (String) getRoleMethod.invoke(message);
                if ("user".equals(role)) {
                    return VIEW_TYPE_USER;
                } else if ("track_button".equals(role)) {
                    return message.isHidden() ? VIEW_TYPE_HIDDEN : VIEW_TYPE_TRACK_BUTTON;
                } else if ("acknowledge_button".equals(role)) {
                    return message.isHidden() ? VIEW_TYPE_HIDDEN : VIEW_TYPE_ACKNOWLEDGE_BUTTON;
                }
            }
        } catch (Exception e) {
            // 如果没有getRole方法，或者调用出错，则按照AI消息处理
        }

        // 默认为AI消息类型
        return VIEW_TYPE_AI;
    }

    @NonNull
    @Override
    public RecyclerView.ViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        if (viewType == VIEW_TYPE_USER) {
            View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_chat_user, parent, false);
            return new UserMessageViewHolder(view);
        } else if (viewType == VIEW_TYPE_AI) {
            View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_chat_bubble, parent, false);
            return new AIMessageViewHolder(view);
        } else if (viewType == VIEW_TYPE_TRACK_BUTTON) {
            View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_track_button, parent, false);
            return new TrackButtonViewHolder(view);
        } else if (viewType == VIEW_TYPE_ACKNOWLEDGE_BUTTON) {
            View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_acknowledge_button, parent, false);
            return new AcknowledgeButtonViewHolder(view);
        } else if (viewType == VIEW_TYPE_HIDDEN) {
            // 创建一个空的、不可见的视图
            View view = new View(parent.getContext());
            view.setLayoutParams(new ViewGroup.LayoutParams(0, 0));
            return new HiddenViewHolder(view);
        }
        // 默认返回AI消息视图
        View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_chat_bubble, parent, false);
        return new AIMessageViewHolder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull RecyclerView.ViewHolder holder, int position) {
        ChatMessage message = messages.get(position);

        if (holder instanceof UserMessageViewHolder) {
            ((UserMessageViewHolder) holder).bind(message);
        } else if (holder instanceof AIMessageViewHolder) {
            ((AIMessageViewHolder) holder).bind(message);
        } else if (holder instanceof TrackButtonViewHolder) {
            ((TrackButtonViewHolder) holder).bind(message);
        } else if (holder instanceof AcknowledgeButtonViewHolder) {
            ((AcknowledgeButtonViewHolder) holder).bind(message);
        }
    }

    @Override
    public int getItemCount() {
        return messages.size();
    }

    public void addMessage(ChatMessage message) {
        messages.add(message);
        notifyItemInserted(messages.size() - 1);
    }

    // 隐藏按钮的方法
    public void hideButtons(String scheduleId, String affair) {
        for (int i = 0; i < messages.size(); i++) {
            ChatMessage message = messages.get(i);
            boolean sameSchedule = scheduleId != null && !scheduleId.isEmpty() && scheduleId.equals(message.getScheduleId());
            boolean sameAffair = affair != null && affair.equals(message.getTrackData());
            if (("track_button".equals(message.getRole()) ||
                 "acknowledge_button".equals(message.getRole())) &&
                (sameSchedule || sameAffair)) {
                message.setHidden(true);
                notifyItemChanged(i);
            }
        }
    }

    // 用户消息的ViewHolder
    static class UserMessageViewHolder extends RecyclerView.ViewHolder {
        LinearLayout messageContainer;

        UserMessageViewHolder(View itemView) {
            super(itemView);
            messageContainer = itemView.findViewById(R.id.userMessageContainer);
        }
        
        void bind(ChatMessage message) {
            // 清空之前的视图
            messageContainer.removeAllViews();
            
            // 设置用户消息文本（取第一条消息）
             if (!message.getTexts().isEmpty()) {
                 TextView textView = new TextView(messageContainer.getContext());
                 textView.setText(sanitizeText(message.getTexts().get(0), message.getRole()));
                 // 行间距参数为 px，这里用 dp 做一次转换以兼容不同分辨率
                 textView.setLineSpacing(dpToPx(messageContainer.getContext(), 4), 1.2f);
                 textView.setTextSize(16);
                 textView.setTextColor(ContextCompat.getColor(messageContainer.getContext(), R.color.ai_on_primary));
                 
                 // 添加到容器中
                 messageContainer.addView(textView);
             }
        }
    }

    // AI消息的ViewHolder
    static class AIMessageViewHolder extends RecyclerView.ViewHolder {
        LinearLayout messageContainer;
        ImageView aiAvatar;

        AIMessageViewHolder(View itemView) {
            super(itemView);
            messageContainer = itemView.findViewById(R.id.aiMessageContainer);
            aiAvatar = itemView.findViewById(R.id.aiAvatar);
        }

        void bind(ChatMessage message) {
            if (aiAvatar != null) {
                AvatarStore.applyAssistantAvatar(aiAvatar, R.drawable.ic_ai_assistant, 6);
            }
            // 清空之前的视图
            messageContainer.removeAllViews();

            // 获取消息列表和类型列表
            List<String> texts = message.getTexts();
            List<String> messageTypes = message.getMessageTypes();

            // 为每条消息创建对应的视图
            for (int i = 0; i < texts.size(); i++) {
                String text = sanitizeText(texts.get(i), message.getRole());
                String messageType = i < messageTypes.size() ? messageTypes.get(i) : "message";
                Context ctx = messageContainer.getContext();

                // message 类型且含贴纸标记 → 图文混排渲染
                if ("message".equals(messageType) && hasStickers(text)) {
                    int textColor = ContextCompat.getColor(ctx, R.color.ai_on_surface);
                    addTextWithStickers(messageContainer, text, textColor, 16);
                    continue;
                }

                // 其他情况：普通 TextView
                TextView textView = new TextView(ctx);
                textView.setText(text);
                textView.setTextSize("message".equals(messageType) ? 16 : 14);
                textView.setLineSpacing(dpToPx(ctx, 4), 1.2f);

                LinearLayout.LayoutParams layoutParams = new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT
                );
                if (i > 0) {
                    layoutParams.topMargin = dpToPx(ctx, 6);
                }
                textView.setLayoutParams(layoutParams);

                 switch (messageType) {
                     case "think":
                         textView.setTypeface(null, Typeface.ITALIC);
                         textView.setTextColor(ContextCompat.getColor(ctx, R.color.ai_muted));
                         textView.setBackgroundResource(R.drawable.bg_inline_think);
                         break;
                     case "tool":
                         textView.setTypeface(Typeface.MONOSPACE);
                         textView.setTextColor(ContextCompat.getColor(ctx, R.color.ai_primary_variant));
                         textView.setBackgroundResource(R.drawable.bg_inline_tool);
                         break;
                     case "system":
                         textView.setTypeface(null, Typeface.BOLD);
                         textView.setTextColor(ContextCompat.getColor(ctx, R.color.ai_secondary_variant));
                         textView.setBackgroundResource(R.drawable.bg_inline_system);
                         break;
                     default:
                         textView.setTypeface(null, Typeface.NORMAL);
                         textView.setTextColor(ContextCompat.getColor(ctx, R.color.ai_on_surface));
                         textView.setBackground(null);
                         break;
                 }

                messageContainer.addView(textView);
            }
        }
    }

    // 隐藏视图的ViewHolder
    static class HiddenViewHolder extends RecyclerView.ViewHolder {
        HiddenViewHolder(View itemView) {
            super(itemView);
        }
    }
    // 跟踪按钮的ViewHolder
    class TrackButtonViewHolder extends RecyclerView.ViewHolder {
        Button trackButton;
        TrackButtonViewHolder(View itemView) {
            super(itemView);
            trackButton = itemView.findViewById(R.id.trackButton);
        }
        void bind(ChatMessage message) {
            if (!message.getTexts().isEmpty()) {
                String affair = message.getTrackData() != null ? message.getTrackData() : message.getTexts().get(0);
                trackButton.setText("开启日程: " + affair);
                // 设置按钮点击事件
                trackButton.setOnClickListener(v -> {
                    Context context = v.getContext();
                    try {
                        // 隐藏所有相关按钮
                        hideButtons(message.getScheduleId(), affair);
                        // 准备跳转
                        Intent intent = new Intent(context, MainActivity.class);
                        intent.putExtra("fragment", "schedule_tracker");
                        intent.putExtra("action", "start_tracking");
                        intent.putExtra("track_data", affair);
                        if (message.getScheduleId() != null && !message.getScheduleId().isEmpty()) {
                            intent.putExtra("schedule_id", message.getScheduleId());
                        }
                        intent.setFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
                        // 添加日志
                        Log.d("ChatAdapter", "发送跳转意图，日程事项: " + affair);

                        // 执行跳转
                        context.startActivity(intent);

                        Toast.makeText(context, "正在跳转到日程页面...", Toast.LENGTH_SHORT).show();
                    } catch (Exception e) {
                        Toast.makeText(context, "跳转失败: " + e.getMessage(), Toast.LENGTH_SHORT).show();
                        e.printStackTrace();
                    }
                });
            }
        }
    }

    class AcknowledgeButtonViewHolder extends RecyclerView.ViewHolder {
        private Button acknowledgeButton;

        public AcknowledgeButtonViewHolder(@NonNull View itemView) {
            super(itemView);
            acknowledgeButton = itemView.findViewById(R.id.acknowledgeButton);
        }

        public void bind(ChatMessage message) {
            String affair = message.getTrackData() != null
                ? message.getTrackData()
                : (message.getTexts().isEmpty() ? "" : message.getTexts().get(0));
            String scheduleId = message.getScheduleId();

            acknowledgeButton.setOnClickListener(v -> {
                // 直接上传数据到服务器
                saveToServer(affair, scheduleId, itemView.getContext());

                // 隐藏所有相关按钮
                hideButtons(scheduleId, affair);
            });
        }
        // 保存日程跟踪：结构化载荷（秒/ISO 时间/布尔）
        private void saveToServer(String affair, String scheduleId, Context context) {
            try {
                ApiService apiService = ApiClient.getApiService(context);

                // 结构化载荷：时长用秒、时间带时区、布尔用布尔
                Map<String, Object> trackingData = new HashMap<>();
                trackingData.put("affair", affair);
                trackingData.put("note", "已知晓");
                trackingData.put("completed_at", TimeFormats.localIso8601());
                trackingData.put("source", "android");
                if (scheduleId != null && !scheduleId.isEmpty()) {
                    trackingData.put("schedule_id", scheduleId);
                    trackingData.put("complete_schedule", true);
                }
                // 发送请求
                apiService.saveScheduleTracking(trackingData).enqueue(new Callback<ResponseBody>() {
                    @Override
                    public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                        if (response.isSuccessful()) {
                            Toast.makeText(context, "已确认日程", Toast.LENGTH_SHORT).show();
                        } else {
                            Toast.makeText(context, NetworkError.fromResponse(response), Toast.LENGTH_SHORT).show();
                        }
                    }
                    @Override
                    public void onFailure(Call<ResponseBody> call, Throwable t) {
                        Toast.makeText(context, NetworkError.fromThrowable(t), Toast.LENGTH_SHORT).show();
                    }
                });

            } catch (Exception e) {
                Toast.makeText(context, "创建请求失败: " + e.getMessage(), Toast.LENGTH_SHORT).show();
            }
        }
    }

    // 新增：获取指定消息的位置
    public int getItemPosition(ChatMessage message) {
        return messages.indexOf(message);
    }

    // 新增：获取指定位置的消息
    public ChatMessage getMessage(int position) {
        if (position >= 0 && position < messages.size()) {
            return messages.get(position);
        }
        return null;
    }

    // 添加更新消息的方法
    public void updateMessage(int position, ChatMessage updatedMessage) {
        if (position >= 0 && position < messages.size()) {
            messages.set(position, updatedMessage);
            notifyItemChanged(position);
        }
    }

    // 新增：清除所有消息
    public void clearMessages() {
        messages.clear();
        notifyDataSetChanged();
    }
    }
