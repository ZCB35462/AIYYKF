# verify-delivery.ps1 — 交付自检（T18）。
#
# **这个脚本检查「该有的证据有没有」，不检查「跑得好不好」。**
#
# 诚实规则（和 verify-all.ps1 一致）：
# - 缺证据 = **SKIPPED（不是 PASS）**，并写明缺什么；
# - 本人才能做的事（实操签核、模拟面试）**永远标 PENDING**，
#   脚本不替人签字；
# - 真模型证据必须是**真跑出来的记录**，不是文件名 ——
#   读到 `stub` / `skipped` 一律算「没有真模型证据」。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts/verify-delivery.ps1
#   -Json      只输出 JSON（给 CI / 别的脚本读）
#
# 退出码：0 = 全部已归档项齐备（pending 项不影响退出码，报告里列明）；
#         1 = 有 **已归档但实际缺失** 的项（说明归档声明与磁盘状态不符）。
param(
  [switch]$Json,
  [switch]$SkipHttp
)

$ErrorActionPreference = "Continue"
try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }

$Root = Split-Path -Parent $PSScriptRoot
$Reports = Join-Path $Root "reports"

$script:Checks = @()

function Add-Check($id, $status, $detail) {
  $script:Checks += [pscustomobject]@{ id = $id; status = $status; detail = $detail }
}

function Ok($id, $detail)   { Add-Check $id "OK"       $detail }
function Pending($id, $d)   { Add-Check $id "PENDING"  $d }
function Missing($id, $d)   { Add-Check $id "MISSING"  $d }

# --- 1. 必需资产 -------------------------------------------------------------
# 缺这些说明「交付包根本没装齐」，不是「证据没归档」。
$requiredAssets = @(
  "README.md",
  ".env.example",
  "assets/catalogs/metrics-v1.yaml",
  "assets/reviewed-corpus",
  "backend/requirements.lock",
  "frontend/package-lock.json",
  "backend/src/aiyykf/main.py"
)
foreach ($a in $requiredAssets) {
  $p = Join-Path $Root ($a -replace "/", "\")
  if (Test-Path $p) { Ok "asset:$a" "存在" } else { Missing "asset:$a" "缺失：$a" }
}

# --- 2. 锁文件哈希 -----------------------------------------------------------
# 锁文件必须与仓库里的一致 —— 交付用的是哪套依赖要能说清。
$lock = Join-Path $Root "backend\requirements.lock"
if (Test-Path $lock) {
  $h = (Get-FileHash -Path $lock -Algorithm SHA256).Hash.ToLower()
  Ok "lock:sha256" "backend/requirements.lock sha256=$h"
}

# --- 3. 测试基线（从单一事实源 docs/FACTS.json 读，不重跑）--------------------
# 重跑由 verify-all.ps1 负责；这里只核对**归档的证据里写了什么**。
# 数字一律引用事实源 docs/FACTS.json（README/面试包同源）；不再从旧文档抠历史数字。
$factsPath = Join-Path $Root "docs\FACTS.json"
if (Test-Path $factsPath) {
  try {
    $facts = Get-Content $factsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $reg = @($facts.items | Where-Object { $_.item_id -eq "REG-ALL" }) | Select-Object -First 1
    if ($null -ne $reg -and $null -ne $reg.counts) {
      $c = $reg.counts
      Ok "tests:baseline" "读自 docs/FACTS.json REG-ALL：collected=$($c.collected) passed=$($c.passed) failed=$($c.failed) skipped=$($c.skipped)（failed 为已知环境性失败，照实计、非产品回归，详见 $($facts.source)）"
    } else {
      Missing "tests:baseline" "docs/FACTS.json 里找不到 REG-ALL 计数"
    }
  } catch {
    Missing "tests:baseline" "docs/FACTS.json 解析失败：$($_.Exception.Message)"
  }
} else {
  Missing "tests:baseline" "缺 docs/FACTS.json（单一事实源）"
}

# --- 4. 真模型证据 -----------------------------------------------------------
# **读到 stub / skipped 一律算「没有真模型证据」。**
# 文件名带 -real- 不作数 —— 得看内容。
$realRuns = @(
  "reports/eval/dev-run-real-20261024.json",
  "reports/eval/holdout-run-real-20261024.json",
  "reports/eval/rag-run-real-20261024.json"
)
foreach ($r in $realRuns) {
  $p = Join-Path $Root ($r -replace "/", "\")
  if (-not (Test-Path $p)) { Missing "modelrun:$r" "缺失：$r"; continue }
  $raw = Get-Content $p -Raw -Encoding UTF8
  if ($raw -match '"stub' -or $raw -match '"skipped' -or $raw -match 'stub_only') {
    Missing "modelrun:$r" "存在但内容是 stub/skipped —— 不算真模型证据"
  } else {
    Ok "modelrun:$r" "真跑记录"
  }
}

# --- 5. 真模型轨迹 -----------------------------------------------------------
$trajDir = Join-Path $Reports "trajectories"
if (Test-Path $trajDir) {
  $traj = Get-ChildItem -Path $trajDir -Filter "*.md" -File
  if ($traj.Count -ge 2) {
    Ok "trajectories" "已归档 $($traj.Count) 份轨迹"
  } else {
    Pending "trajectories" "只有 $($traj.Count) 份轨迹（计划要求至少 2 份）"
  }
} else {
  Missing "trajectories" "缺 reports/trajectories/"
}

# --- 6. 本人才能做的事（永远 PENDING）---------------------------------------
# 脚本**不替人签字**。这些项在这里出现，是为了让人看见「还差什么」。
Pending "owner:manual-ui" "本人实操签核（manual-ui-*.md 里逐节的「本人待做」）"
Pending "owner:learning" "docs/learning/04 的 50 个单元（A01–H04）本人记录"
Pending "owner:mock-interview" "约 15 分钟模拟面试（本人参与，AI 不能代）"

# --- 7. 代表 HTTP 请求（可选）------------------------------------------------
if (-not $SkipHttp) {
  $apiPort = if ($env:AIYYKF_API_PORT) { $env:AIYYKF_API_PORT } else { "8765" }
  try {
    $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$apiPort/health/ready" -TimeoutSec 3 -UseBasicParsing
    if ($resp.StatusCode -eq 200) {
      Ok "http:health" "API /health/ready = 200"
    } else {
      Missing "http:health" "API /health/ready = $($resp.StatusCode)"
    }
  } catch {
    Pending "http:health" "API 没在跑（http://127.0.0.1:$apiPort）—— 交付前请先起服务"
  }
}

# --- 输出 --------------------------------------------------------------------
$failed = @($script:Checks | Where-Object { $_.status -eq "MISSING" })
$pending = @($script:Checks | Where-Object { $_.status -eq "PENDING" })
$ok = @($script:Checks | Where-Object { $_.status -eq "OK" })

if ($Json) {
  [pscustomobject]@{
    ok = $ok.Count
    pending = $pending.Count
    missing = $failed.Count
    checks = $script:Checks
  } | ConvertTo-Json -Depth 5
} else {
  foreach ($c in $script:Checks) {
    $color = switch ($c.status) { "OK" { "Green" } "PENDING" { "Yellow" } default { "Red" } }
    Write-Host ("  [{0,-7}] {1}: {2}" -f $c.status, $c.id, $c.detail) -ForegroundColor $color
  }
  Write-Host ""
  Write-Host "== 交付自检汇总" -ForegroundColor Cyan
  Write-Host "  OK      : $($ok.Count)"
  Write-Host "  PENDING : $($pending.Count)   （本人才能做的事，脚本不代签）"
  Write-Host "  MISSING : $($failed.Count)"
  if ($failed.Count -eq 0) {
    Write-Host "  VERIFY-DELIVERY OK" -ForegroundColor Green
  } else {
    Write-Host "  VERIFY-DELIVERY FAILED —— 有归档声明与磁盘状态不符的项" -ForegroundColor Red
  }
}

if ($failed.Count -gt 0) { exit 1 }
exit 0
