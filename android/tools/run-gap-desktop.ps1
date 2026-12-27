param([switch]$Model,[switch]$Holdout,[string]$Run="desktop")
$ErrorActionPreference="Stop"
$android=Split-Path $PSScriptRoot
$root=Split-Path $android
$jdk="E:\Android\AndroidStudio\jbr"
$lib=(Get-ChildItem "$HOME\.gradle\wrapper\dists\gradle-9.6.0-bin" -Recurse -Filter kotlin-compiler-embeddable-*.jar | Select-Object -First 1).DirectoryName
$stdlib=(Get-ChildItem "$lib\kotlin-stdlib-*.jar" | Where-Object Name -Match 'stdlib-\d' | Select-Object -First 1).FullName
$gson=(Get-ChildItem "$HOME\.gradle\caches\modules-2\files-2.1\com.google.code.gson\gson" -Filter 'gson-*.jar' -Recurse | Where-Object Name -Match '^gson-[0-9.]+\.jar$' | Select-Object -First 1).FullName
if (!$lib -or !$stdlib -or !$gson) { throw "Run Gradle dependency resolution first" }
if ($Run -notmatch '^[a-zA-Z0-9-]+$') { throw "Invalid run label" }
$out=Join-Path $root "output\regional\$Run"
New-Item -ItemType Directory -Force -Path $out | Out-Null
$src=Join-Path $android 'app\src\main\java\com\example\digitalselection\offline'
& "$jdk\bin\java.exe" -cp "$lib\*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -cp "$stdlib;$gson" -d "$out\gap.jar" "$src\GapCheck.kt" "$src\GapBenchmark.kt" "$PSScriptRoot\GapDesktop.kt"
if ($LASTEXITCODE) { throw "Compilation failed" }
$name=if ($Holdout) { "gap_holdout" } else { "gap_benchmark" }
$opts=if ($Model) { "--model" } else { "--rules" }
& "$jdk\bin\java.exe" -cp "$out\gap.jar;$stdlib;$gson" GapDesktopKt "$android\app\src\debug\assets\$name.json" "$out\$name$opts.json" $opts
if ($LASTEXITCODE) { throw "Evaluation failed" }
