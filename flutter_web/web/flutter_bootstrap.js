{{flutter_js}}
{{flutter_build_config}}

// Flutter gives each build a version. Keep the compiled app and the inline
// loader together even when the browser has an older main.dart.js cached.
const buildVersion = {{flutter_service_worker_version}} ?? Date.now();
for (const build of _flutter.buildConfig.builds) {
  if (build.mainJsPath) {
    build.mainJsPath += "?v=" + buildVersion;
  }
}
_flutter.loader.load();
