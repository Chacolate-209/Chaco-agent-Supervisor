
plugins {
    alias(libs.plugins.android.application)
    id("com.gradle.develocity") version "3.17.6" apply false
}

android {
    namespace = "com.example.ai_receiver"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.example.ai_receiver"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    
    buildFeatures {
        buildConfig = true
        viewBinding = true
    }
    
    // 添加打包选项，解决META-INF/INDEX.LIST冲突
    packaging {
        resources {
            excludes += listOf(
                "META-INF/INDEX.LIST",
                "META-INF/io.netty.versions.properties",  // 添加这一行解决 netty 版本冲突
                "META-INF/DEPENDENCIES",
                "META-INF/LICENSE",
                "META-INF/LICENSE.txt",
                "META-INF/license.txt",
                "META-INF/NOTICE",
                "META-INF/NOTICE.txt",
                "META-INF/notice.txt",
                "META-INF/ASL2.0",
                "META-INF/*.kotlin_module"
            )
        }
    }
}

configurations.all {
    resolutionStrategy {
        force("org.jetbrains:annotations:23.0.0")
    }
}

dependencies {
    // AndroidX 核心库
    implementation(libs.androidx.recyclerview.v110)
    implementation(libs.androidx.lifecycle.livedata.ktx.v240)
    implementation(libs.androidx.viewpager2.v110)
    implementation(libs.appcompat)
    implementation(libs.constraintlayout)
    
    // Material Design
    implementation(libs.material)
    // 注意：移除重复的 material 依赖
    // implementation(libs.material.v170)
    // implementation(libs.material.v190)
    
    // Room 数据库
    implementation(libs.androidx.room.runtime)
    implementation(libs.androidx.room.ktx)
    implementation(libs.androidx.room.common)
    implementation(libs.androidx.room.rxjava2)
    implementation(libs.androidx.room.rxjava3)
    implementation(libs.androidx.room.guava)

    annotationProcessor(libs.androidx.room.compiler)
    testImplementation(libs.androidx.room.testing)
    
    // Lifecycle 组件
    implementation(libs.lifecycle.livedata.ktx)
    implementation(libs.lifecycle.viewmodel.ktx)
    
    // Navigation 组件
    implementation(libs.navigation.fragment)
    implementation(libs.navigation.ui)
    
    // Retrofit 网络请求
    implementation(libs.converter.gson)
    implementation(libs.okhttp)
    implementation(libs.adapter.rxjava2)
    
    // 图表库
    implementation("com.github.PhilJay:MPAndroidChart:v3.1.0")
    
    // Firebase
    implementation(libs.firebase.appdistribution.gradle)
    
    // Google Play Services
    implementation("com.google.android.gms:play-services-base:18.2.0")
    
    // 本地库
    implementation(fileTree(mapOf("dir" to "libs", "include" to listOf("*.jar", "*.aar"))))
    
    // 测试库
    testImplementation(libs.junit)
    androidTestImplementation(libs.ext.junit)
    androidTestImplementation(libs.espresso.core)
}
