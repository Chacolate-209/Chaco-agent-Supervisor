package com.example.ai_receiver;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.MenuItem;
import android.view.Menu;
import android.widget.Toast;
import com.example.ai_receiver.service.NotificationService;
import com.example.ai_receiver.network.ServerSettings;
import com.example.ai_receiver.ui.SettingsActivity;
import com.example.ai_receiver.utils.NotificationHelper;
import androidx.annotation.NonNull;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import androidx.navigation.NavController;
import androidx.navigation.NavOptions;
import androidx.navigation.Navigation;
import androidx.navigation.ui.AppBarConfiguration;
import androidx.navigation.ui.NavigationUI;
import androidx.appcompat.app.AppCompatActivity;
import com.example.ai_receiver.databinding.ActivityMainBinding;
public class MainActivity extends AppCompatActivity {
    private AppBarConfiguration mAppBarConfiguration;
    private ActivityMainBinding binding;
    private String activeHost;

    @Override
    protected void onRestart() {
        super.onRestart();
        if (!ServerSettings.getConnectUrl(this).equals(activeHost)) {
            // A fresh activity owns the new host's fragments, clients and SSE streams.
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP));
        }
    }
    private void requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, android.Manifest.permission.POST_NOTIFICATIONS) !=
                    PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this,
                        new String[]{android.Manifest.permission.POST_NOTIFICATIONS}, 
                        101);
            }
        }
    }
    
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        activeHost = ServerSettings.getConnectUrl(this);
        super.onCreate(savedInstanceState);
        
        // 启动通知服务
        startService(new Intent(this, NotificationService.class));
        
        // 创建通知渠道
        NotificationHelper.createNotificationChannel(this);
        
        // 请求通知权限
        requestNotificationPermission();
        
        binding = ActivityMainBinding.inflate(getLayoutInflater());
        setContentView(binding.getRoot());

        setSupportActionBar(binding.appBarMain.toolbar);
        mAppBarConfiguration = new AppBarConfiguration.Builder(
                R.id.nav_home,
                R.id.nav_agent_workbench,
                R.id.nav_data_upload,
                R.id.nav_schedule,
                R.id.nav_file_manager)
                .build();
        NavController navController = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
        NavigationUI.setupActionBarWithNavController(this, navController, mAppBarConfiguration);
        NavigationUI.setupWithNavController(binding.appBarMain.bottomNavigation, navController);
        
        // 添加导航监听器，确保导航状态和UI同步
        navController.addOnDestinationChangedListener((controller, destination, arguments) -> {
            // 更新标题
            if (getSupportActionBar() != null) {
                getSupportActionBar().setTitle(destination.getLabel());
            }
            
            // Keep the bottom navigation in sync for the five primary destinations.
            int destinationId = destination.getId();
            if (destinationId == R.id.nav_home
                    || destinationId == R.id.nav_agent_workbench
                    || destinationId == R.id.nav_data_upload
                    || destinationId == R.id.nav_schedule
                    || destinationId == R.id.nav_file_manager) {
                binding.appBarMain.bottomNavigation.getMenu().findItem(destinationId).setChecked(true);
            }
        });

        binding.getRoot().post(() -> {
            // 处理从通知跳转的逻辑
            handleNotificationIntent(getIntent());
        });
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        // Inflate the menu; this adds items to the action bar if it is present.
        getMenuInflater().inflate(R.menu.main, menu);
        return true;
    }
    @Override
    public boolean onSupportNavigateUp() {
        NavController navController = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
        return NavigationUI.navigateUp(navController, mAppBarConfiguration)
                || super.onSupportNavigateUp();
    }
    @Override
    public boolean onOptionsItemSelected(@NonNull MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_settings) {
            // 启动设置页面（例如 SettingsActivity）
            Intent intent = new Intent(this, SettingsActivity.class);
            startActivity(intent);
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleNotificationIntent(intent);
    }

    private void handleNotificationIntent(Intent intent) {
        if (intent != null) {
            // 处理跳转到HomeFragment的逻辑
            if (intent.hasExtra("target_fragment")) {
                String targetFragment = intent.getStringExtra("target_fragment");
                if ("home".equals(targetFragment)) {
                    try {
                        NavController navController = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
                        
                        // 导航到HomeFragment
                        if (navController.getCurrentDestination() != null
                                && navController.getCurrentDestination().getId() != R.id.nav_home) {
                            boolean poppedToHome = navController.popBackStack(R.id.nav_home, false);
                            if (!poppedToHome) {
                                NavOptions navOptions = new NavOptions.Builder()
                                        .setLaunchSingleTop(true)
                                        .build();
                                navController.navigate(R.id.nav_home, null, navOptions);
                            }
                        }
                        
                        binding.appBarMain.bottomNavigation.setSelectedItemId(R.id.nav_home);
                        
                        Log.d("MainActivity", "成功导航到HomeFragment");
                        
                    } catch (Exception e) {
                        Log.e("MainActivity", "导航到HomeFragment时出错", e);
                        Toast.makeText(this, "导航到主页时出错: " + e.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                    return; // 处理完成后返回
                }
            }
            
            // 原有的fragment处理逻辑
            if (intent.hasExtra("fragment")) {
                String fragmentName = intent.getStringExtra("fragment");
                if ("quick_note".equals(fragmentName)) {
                    NavController controller = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
                    controller.navigate(R.id.nav_quick_note, null, new NavOptions.Builder().setLaunchSingleTop(true).build());
                    return;
                }
                if ("account".equals(fragmentName)) {
                    try {
                        NavController navController = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
                        navController.popBackStack(navController.getGraph().getStartDestinationId(), false);
                        navController.navigate(R.id.nav_data_upload);
                        binding.appBarMain.bottomNavigation.setSelectedItemId(R.id.nav_data_upload);
                        Log.d("MainActivity", "account deep-link redirected to timeline");
                    } catch (Exception e) {
                        Log.e("MainActivity", "导航上传/个人数据时出错", e);
                        Toast.makeText(this, "导航失败: " + e.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                }
                else if ("agent_workbench".equals(fragmentName)) {
                    try {
                        NavController navController = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
                        navController.popBackStack(navController.getGraph().getStartDestinationId(), false);
                        navController.navigate(R.id.nav_agent_workbench);
                        Log.d("MainActivity", "agent workbench deep-link opened");
                    } catch (Exception e) {
                        Log.e("MainActivity", "打开工作台时出错", e);
                    }
                }
                // 在 handleNotificationIntent 方法中的 schedule_tracker 部分
                else if ("schedule_tracker".equals(fragmentName)) {
                    try {
                        // 使用正确的导航ID
                        NavController navController = Navigation.findNavController(this, R.id.nav_host_fragment_content_main);
                        
                        // 添加日志以便调试
                        Log.d("MainActivity", "正在导航到日程跟踪页面");
                        
                        // 获取日程事项数据
                        String trackData = "";
                        if (intent.hasExtra("track_data")) {
                            trackData = intent.getStringExtra("track_data");
                            Log.d("MainActivity", "日程事项: " + trackData);
                        }
                        String scheduleId = "";
                        if (intent.hasExtra("schedule_id")) {
                            scheduleId = intent.getStringExtra("schedule_id");
                            Log.d("MainActivity", "日程ID: " + scheduleId);
                        }
                        
                        Bundle args = new Bundle();
                        args.putString("schedule_id", intent.getStringExtra("schedule_id"));
                        args.putString("track_data", intent.getStringExtra("track_data"));
                        navController.navigate(R.id.nav_schedule_tracker, args);

                        Log.d("MainActivity", "成功打开日程跟踪页面");
                        
                        binding.appBarMain.bottomNavigation.getMenu().findItem(R.id.nav_schedule).setChecked(true);
                        
                    } catch (Exception e) {
                        Log.e("MainActivity", "导航到日程跟踪页面时出错", e);
                        Toast.makeText(this, "导航到日程跟踪页面时出错: " + e.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                }
            }
        }
    }
}
