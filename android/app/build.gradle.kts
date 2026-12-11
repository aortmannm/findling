import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// One version for the whole project: pyproject.toml (docs/RELEASING.md).
val findlingVersion: String =
    Regex("""(?m)^version\s*=\s*"(\d+)\.(\d+)\.(\d+)"""")
        .find(rootDir.resolve("../pyproject.toml").readText())
        ?.let { it.groupValues.drop(1).joinToString(".") }
        ?: error("no MAJOR.MINOR.PATCH version in pyproject.toml")
val (major, minor, patch) = findlingVersion.split(".").map(String::toInt)

// Release signing: only when the release workflow provides the owner's key.
val keystore: String? = System.getenv("FINDLING_KEYSTORE")

android {
    namespace = "io.github.aortmannm.findling"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.aortmannm.findling"
        minSdk = 29
        targetSdk = 35
        versionCode = major * 10_000 + minor * 100 + patch
        versionName = findlingVersion
    }

    buildFeatures {
        buildConfig = true
    }

    signingConfigs {
        if (keystore != null) {
            create("release") {
                storeFile = file(keystore)
                storePassword = System.getenv("FINDLING_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("FINDLING_KEY_ALIAS")
                keyPassword = System.getenv("FINDLING_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            if (keystore != null) signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    testImplementation("junit:junit:4.13.2")
}
