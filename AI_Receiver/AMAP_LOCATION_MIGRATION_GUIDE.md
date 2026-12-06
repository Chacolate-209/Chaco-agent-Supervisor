# 高德定位 SDK 迁移指南

## 已完成的修改

###  1. 添加依赖
✅ 在 `app/build.gradle.kts` 中添加了高德定位 SDK:
```kotlin
implementation("com.amap.api:location:6.4.3")
```

### 2. 更新权限
✅ 在 `AndroidManifest.xml` 中添加了定位相关权限:
- `FOREGROUND_SERVICE_LOCATION` - 前台服务定位权限
- `ACCESS_BACKGROUND_LOCATION` - 后台定位权限(可选)

### 3. 修改 Java 代码
✅ 已修改 `LocationTrackingFragment.java`:
- 导入高德定位相关类
- 将成员变量从 Google 定位改为高德定位
- 实现了 `initLocationServices()` 方法

## 需要手动完成的修改

由于文件编码问题，以下方法需要手动修改：

### 修改 `updateCurrentLocation` 方法

找到 366 行左右的方法，将参数从 `Location` 改为 `AMapLocation`:

```java
// 原代码
private void updateCurrentLocation(Location location) {
    String locationText = String.format(Locale.getDefault(),
            "%.6f, %.6f\nAccuracy: %.1fm",
            location.getLatitude(), location.getLongitude(), location.getAccuracy());
    tvCurrentLocation.setText(locationText);
    updateCurrentLocationMarker(location);
}

// 修改为
private void updateCurrentLocation(AMapLocation location) {
    String locationText = String.format(Locale.getDefault(),
            "%.6f, %.6f\n精度: %.1fm\n%s",
            location.getLatitude(), location.getLongitude(),
            location.getAccuracy(),
            location.getAddress() != null ? location.getAddress() : "");
    tvCurrentLocation.setText(locationText);
    updateCurrentLocationMarker(location);

    // 首次定位时移动地图到当前位置
    if (aMap != null && !isTracking) {
        LatLng latLng = new LatLng(location.getLatitude(), location.getLongitude());
        aMap.moveCamera(CameraUpdateFactory.newLatLngZoom(latLng, 16f));
    }
}
```

### 修改 `updateCurrentLocationMarker` 方法

找到 375 行左右的方法，将参数从 `Location` 改为 `AMapLocation`:

```java
// 原代码
private void updateCurrentLocationMarker(Location location) {
    if (aMap == null) {
        return;
    }
    LatLng latLng = new LatLng(location.getLatitude(), location.getLongitude());
    if (currentLocationMarker == null) {
        currentLocationMarker = aMap.addMarker(new MarkerOptions()
                .position(latLng)
                .anchor(0.5f, 0.5f)
                .icon(BitmapDescriptorFactory.defaultMarker(BitmapDescriptorFactory.HUE_AZURE)));
    } else {
        currentLocationMarker.setPosition(latLng);
    }
}

// 修改为
private void updateCurrentLocationMarker(AMapLocation location) {
    if (aMap == null) {
        return;
    }
    LatLng latLng = new LatLng(location.getLatitude(), location.getLongitude());
    if (currentLocationMarker == null) {
        currentLocationMarker = aMap.addMarker(new MarkerOptions()
                .position(latLng)
                .anchor(0.5f, 0.5f)
                .icon(BitmapDescriptorFactory.defaultMarker(BitmapDescriptorFactory.HUE_AZURE)));
    } else {
        currentLocationMarker.setPosition(latLng);
    }
}
```

### 修改 `sendLocationToServer` 方法

找到该方法（约 520行），将参数从 `Location` 改为 `AMapLocation`:

```java
// 原代码
private void sendLocationToServer(Location location) {
    ApiService apiService = ApiClient.getApiService(requireContext());
    Map<String, Object> trackingData = new HashMap<>();
    trackingData.put("trackingId", currentTrackingId);
    trackingData.put("latitude", location.getLatitude());
    trackingData.put("longitude", location.getLongitude());
    trackingData.put("accuracy", location.getAccuracy());
    trackingData.put("timestamp", System.currentTimeMillis());
    // ...
}

// 修改为
private void sendLocationToServer(AMapLocation location) {
    ApiService apiService = ApiClient.getApiService(requireContext());
    Map<String, Object> trackingData = new HashMap<>();
    trackingData.put("trackingId", currentTrackingId);
    trackingData.put("latitude", location.getLatitude());
    trackingData.put("longitude", location.getLongitude());
    trackingData.put("accuracy", location.getAccuracy());
    trackingData.put("timestamp", System.currentTimeMillis());
    // ...
}
```

### 修改 `onResume` 方法

找到约 570 行的 `onResume` 方法，将 Google 定位调用改为高德定位:

```java
// 原代码
@Override
public void onResume() {
    super.onResume();
    if (mapView != null) {
        mapView.onResume();
    }
    if (checkLocationPermission() && fusedLocationClient != null) {
        fusedLocationClient.requestLocationUpdates(locationRequest, locationCallback, Looper.getMainLooper());
        fusedLocationClient.getLastLocation()
                .addOnSuccessListener(location -> {
                    if (location != null) {
                        currentLocation = location;
                        updateCurrentLocation(location);
                    }
                });
    }
    loadSavedMarkers();
}

// 修改为
@Override
public void onResume() {
    super.onResume();
    if (mapView != null) {
        mapView.onResume();
    }
    if (checkLocationPermission() && locationClient != null) {
        locationClient.startLocation();
    }
    loadSavedMarkers();
}
```

### 修改 `onPause` 方法

找到约 590 行的 `onPause` 方法:

```java
// 原代码
@Override
public void onPause() {
    super.onPause();
    if (mapView != null) {
        mapView.onPause();
        Log.d(TAG, "MapView onPause called");
    }

    if (fusedLocationClient != null && !isTracking) {
        fusedLocationClient.removeLocationUpdates(locationCallback);
    }
}

// 修改为
@Override
public void onPause() {
    super.onPause();
    if (mapView != null) {
        mapView.onPause();
        Log.d(TAG, "MapView onPause called");
    }

    // 如果不在跟踪状态，停止定位以节省电量
    if (locationClient != null && !isTracking) {
        locationClient.stopLocation();
    }
}
```

### 修改 `onDestroy` 方法

找到约 608 行的 `onDestroy` 方法:

```java
// 原代码
@Override
public void onDestroy() {
    super.onDestroy();
    if (isTracking) {
        stopLocationTracking();
    }
    if (mapView != null) {
        mapView.onDestroy();
    }
}

// 修改为
@Override
public void onDestroy() {
    super.onDestroy();
    if (isTracking) {
        stopLocationTracking();
    }
    // 销毁定位客户端
    if (locationClient != null) {
        locationClient.onDestroy();
        locationClient = null;
    }
    if (mapView != null) {
        mapView.onDestroy();
    }
}
```

## 测试步骤

1. 在 `gradle.properties` 中配置高德地图 API Key
2. 清理并重新构建项目:
   ```bash
   cd AI_ReceiverL
   ./gradlew clean
   ./gradlew build
   ```
3. 运行应用并测试:
   - 授予定位权限
   - 点击定位按钮查看当前位置
   - 测试位置跟踪功能
   - 验证地址解析是否正常显示

## 高德定位优势

- ✅ 国内定位更准确
- ✅ 支持地址解析（逆地理编码）
- ✅ 降低对 Google 服务的依赖
- ✅ 更好的电量管理
- ✅ 统一使用高德生态

