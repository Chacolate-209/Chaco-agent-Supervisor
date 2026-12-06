package com.example.ai_receiver.utils;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;
import androidx.core.app.RemoteInput;

public class NotificationReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent.getAction();
        
        if ("ACTION_REPLY".equals(action)) {
            // 处理回复操作
            Bundle remoteInput = RemoteInput.getResultsFromIntent(intent);
            if (remoteInput != null) {
                String reply = remoteInput.getCharSequence("key_text_reply").toString();
                // 处理回复内容
                Toast.makeText(context, "回复: " + reply, Toast.LENGTH_SHORT).show();
                
                // 这里可以添加将回复发送到服务器的代码
            }
        }
        // 将来可以添加更多的操作处理
    }
}