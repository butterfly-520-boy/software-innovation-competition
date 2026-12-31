import java.nio.file.Files

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

// Bound candidate builds must identify the exact clean checkout. Plain development
// builds are intentionally marked unbound. The repository root is not embedded.
val sourceCommit = providers.gradleProperty("dsSourceCommit").orNull
if (sourceCommit != null) {
    require(Regex("[0-9a-f]{40}").matches(sourceCommit)) { "Candidate source commit must be a full lowercase SHA-1" }
    val repository = providers.gradleProperty("dsRepositoryRoot").orNull?.let(::file)
        ?: rootProject.projectDir.parentFile
    require(Files.isSameFile(repository.resolve("android").toPath(),rootProject.projectDir.toPath())) {
        "Candidate repository must contain this exact Android module"
    }
    fun git(vararg args: String): String {
        val process = ProcessBuilder(listOf("git", *args)).directory(repository).redirectErrorStream(true).start()
        val output = process.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }.trim()
        require(process.waitFor() == 0) { "Cannot verify candidate Git state" }
        return output
    }
    require(git("rev-parse","HEAD") == sourceCommit) { "Candidate source SHA does not equal HEAD" }
    require(git("status","--porcelain","--untracked-files=no").isEmpty()) { "Candidate tracked sources must be clean" }
    require(git("ls-files","--others","--exclude-standard","--","android/app/src","android/gradle").isEmpty() &&
        git("ls-files","--others","--ignored","--exclude-standard","--","android/app/src/main/assets",
            "android/app/src/main/res","android/app/src/main/java").isEmpty()) {
        "Unexpected untracked Android source or packaged asset"
    }
    val nativePath = "android/app/src/main/cpp/vendor/llama.cpp"
    require(git("rev-parse","HEAD:$nativePath") == git("-C",nativePath,"rev-parse","HEAD") &&
        git("-C",nativePath,"status","--porcelain","--untracked-files=normal").isEmpty()) {
        "Native source does not match clean pinned Git dependency"
    }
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
        versionCode = 53
        versionName = "1.0.0-rc.2"
        manifestPlaceholders["dsSourceCommit"] = sourceCommit ?: "development-unbound"
        manifestPlaceholders["dsBuildRole"] = if (qaEmulator) "qa-x86_64" else "arm64"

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
