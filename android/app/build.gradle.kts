plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

val versionText = Regex("""__version__ = "(.+)"""").find(file("../../offloop/__init__.py").readText())!!.groupValues[1]

// Python-код общий с версией для ПК, сюда кладём его копию
val pythonDir = layout.buildDirectory.dir("offloop-python").get().asFile
project.sync {
    from("../../offloop") { exclude("__pycache__", "__main__.py"); into("offloop") }
    into(pythonDir)
}

android {
    namespace = "app.offloop"
    compileSdk = 36
    defaultConfig {
        applicationId = "app.offloop"
        minSdk = 26
        targetSdk = 35
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = versionText
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

chaquopy {
    defaultConfig {
        version = "3.13"
        pip {
            install("flask>=3.1,<4")
            install("waitress>=3,<4")
            install("requests>=2.32,<3")
            install("ytmusicapi>=1.12,<2")
            install("yt-dlp>=2026.12.12")
            install("segno>=1.6,<2")
        }
    }
    sourceSets { getByName("main") { srcDir(pythonDir) } }
}
