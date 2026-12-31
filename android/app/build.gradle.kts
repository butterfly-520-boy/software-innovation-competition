plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

// Explicit, separate test-only APK. The normal/release build remains ARM64.
val qaEmulator = providers.gradleProperty("dsQaEmulator").orNull == "true"
if (qaEmulator) {
    val allowed = setOf("assembleDebug","assembleDebugAndroidTest","testDebugUnitTest")
    require(gradle.startParameter.taskNames.isNotEmpty() &&
        gradle.startParameter.taskNames.all { it.substringAfterLast(':') in allowed }) {
        "dsQaEmulator is restricted to explicit local debug and instrumentation builds"
    }
    layout.buildDirectory.set(layout.projectDirectory.dir("build-qa-emulator"))
}

android {
    namespace = "com.example.digitalselection"
    ndkVersion = "30.0.16248370"
    externalNativeBuild { cmake {
        path("src/main/cpp/CMakeLists.txt")
        version = "3.31.6"
        if (qaEmulator) buildStagingDirectory = file(".cxx/qa-emulator")
    } }
    compileSdk {
        version = release(37)
    }

    defaultConfig {
        applicationId = "com.example.digitalselection"
        ndk { abiFilters += if (qaEmulator) "x86_64" else "arm64-v8a" }
        externalNativeBuild { cmake { arguments += "-DCMAKE_BUILD_TYPE=Release"; cppFlags += "-O3" } }
        minSdk = 26
        targetSdk = 37
        versionCode = 52
        versionName = "1.0.0-rc.1"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        debug {
            buildConfigField("String", "API_BASE_URL", "\"http://127.0.0.1:8765\"")
        }
        release {
            buildConfigField("String", "API_BASE_URL", "\"\"")
            optimization {
                enable = true
                packageScope = setOf("androidx.**", "kotlin.**", "kotlinx.**")
            }
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    // Contract responses are public test fixtures, packaged only into instrumentation.
    sourceSets.getByName("androidTest").assets.srcDir("src/test/resources/contracts")
}

dependencies {
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.viewmodel.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.gson)
    implementation(libs.okhttp)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.mockwebserver)
    testImplementation(libs.junit)
    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
    debugImplementation(libs.androidx.compose.ui.tooling)
}
