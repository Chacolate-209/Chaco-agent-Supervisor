package com.example.ai_receiver.utils;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.app.RemoteInput;
import com.example.ai_receiver.MainActivity;
import com.example.ai_receiver.R;

public class NotificationHelper {
    private static final String CHANNEL_ID = "ai_receiver_channel";
    private static final String CHANNEL_NAME = "Chaco";
    private static final String CHANNEL_DESCRIPTION = "Chaco发送的消息";
    // 创建通知渠道
    public static void createNotificationChannel(Context context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL_ID,
                    CHANNEL_NAME,
                    NotificationManager.IMPORTANCE_DEFAULT
            );
            channel.setDescription(CHANNEL_DESCRIPTION);
            
            NotificationManager notificationManager = context.getSystemService(NotificationManager.class);
            notificationManager.createNotificationChannel(channel);
        }
    }
    // 显示带有按钮的通知
    public static void showNotificationWithActions(Context context, String title, String message, 
                                                  int notificationId, String[] actionTitles, 
                                                  PendingIntent[] actionIntents) {
        // 创建点击通知时的Intent
        Intent intent = new Intent(context, MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        PendingIntent pendingIntent = PendingIntent.getActivity(
                context, 0, intent, PendingIntent.FLAG_IMMUTABLE);

        // 构建通知
        NotificationCompat.Builder builder = new NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_notification)
                .setContentTitle(title)
                .setContentText(message)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(pendingIntent)
                .setAutoCancel(true);
        
        // 添加按钮操作
        if (actionTitles != null && actionIntents != null) {
            for (int i = 0; i < actionTitles.length && i < actionIntents.length; i++) {
                builder.addAction(new NotificationCompat.Action(
                        R.drawable.ic_action, // 按钮图标
                        actionTitles[i],      // 按钮文字
                        actionIntents[i]      // 按钮点击事件
                ));
            }
        }

        // 显示通知
        NotificationManagerCompat notificationManager = NotificationManagerCompat.from(context);
        notificationManager.notify(notificationId, builder.build());
    }
    
    // 创建回复操作的通知（带有直接回复功能）
    public static void showReplyNotification(Context context, String title, String message, int notificationId) {
        // 创建点击通知时的Intent
        Intent intent = new Intent(context, MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        PendingIntent pendingIntent = PendingIntent.getActivity(
                context, 0, intent, PendingIntent.FLAG_IMMUTABLE);
                
        // 创建回复操作的Intent
        Intent replyIntent = new Intent(context, NotificationReceiver.class);
        replyIntent.setAction("ACTION_REPLY");
        PendingIntent replyPendingIntent = PendingIntent.getBroadcast(
                context, 0, replyIntent, PendingIntent.FLAG_MUTABLE);
                
        // 创建回复输入
        RemoteInput remoteInput = new RemoteInput.Builder("key_text_reply")
                .setLabel("回复...")
                .build();
                
        // 创建回复操作
        NotificationCompat.Action replyAction = new NotificationCompat.Action.Builder(
                R.drawable.ic_reply,
                "回复",
                replyPendingIntent)
                .addRemoteInput(remoteInput)
                .build();
                
        // 构建通知
        NotificationCompat.Builder builder = new NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_notification)
                .setContentTitle(title)
                .setContentText(message)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(pendingIntent)
                .addAction(replyAction)
                .setAutoCancel(true);
                
        // 显示通知
        NotificationManagerCompat notificationManager = NotificationManagerCompat.from(context);
        notificationManager.notify(notificationId, builder.build());
    }
    
    // 显示简单通知（不带按钮）
    public static void showSimpleNotification(Context context, String title, String message, int notificationId) {
        // 创建点击通知时的Intent
        Intent intent = new Intent(context, MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        PendingIntent pendingIntent = PendingIntent.getActivity(
                context, 0, intent, PendingIntent.FLAG_IMMUTABLE);

        // 构建通知
        NotificationCompat.Builder builder = new NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_notification)
                .setContentTitle(title)
                .setContentText(message)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(pendingIntent)
                .setAutoCancel(true);
        
        // 显示通知
        NotificationManagerCompat notificationManager = NotificationManagerCompat.from(context);
        try {
            notificationManager.notify(notificationId, builder.build());
        } catch (SecurityException e) {
            // 处理Android 13及以上版本可能的权限问题
            e.printStackTrace();
        }
    }
}