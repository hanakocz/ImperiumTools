<#
Imperium Save Archiver - https://github.com/hanakocz/ImperiumTools

The game keeps only the last 3 autosaves. While the game runs, this script copies every
autosave and manual save into its own folder, sorted by game:

    %APPDATA%\Godot\app_userdata\Imperium\savearchive\<date> <empire> <size>\day_0480_auto.json

What it does:      reads the .json files directly inside the game's "saves" folder and writes
                   exact copies into "savearchive". It stops when the game closes.
What it never does: change, move or delete a save, overwrite an archived file, use the
                   internet, need admin rights, or touch the game itself.

How to start it:   see ImperiumSaveArchiver.cmd.
#>
param(
    [string]$SavesDir    = (Join-Path $env:APPDATA 'Godot\app_userdata\Imperium\saves'),
    [string]$ArchiveDir  = (Join-Path $env:APPDATA 'Godot\app_userdata\Imperium\savearchive'),
    [string]$GameProcess = 'Imperium',
    # How long to wait for the game to appear. 0 = as long as it takes.
    [int]$StartTimeoutSeconds = 0
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$InfoName = 'archive-info.json'   # in every game folder: says which galaxy the folder belongs to
$PollMs   = 250                   # at top speed the game writes an autosave about every second

$folders  = @{}   # galaxy id -> folder path
$done     = @{}   # "modified time|size" of files already handled
$failures = @{}   # the same key -> how often reading it failed

function Write-Log([string]$Text) {
    $line = '{0}  {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Text
    Write-Host $line
    try { [IO.File]::AppendAllText((Join-Path $ArchiveDir 'archiver.log'), $line + "`r`n") } catch { }
}

# Reads the whole file in one go. The sharing mode lets the game write, rename or delete the
# file in the meantime, so the script can never get in the way of a save.
function Read-SaveBytes([string]$Path) {
    $share  = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
    $stream = New-Object IO.FileStream($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
    try {
        $bytes = New-Object byte[] $stream.Length
        $read = 0
        while ($read -lt $bytes.Length) {
            $n = $stream.Read($bytes, $read, $bytes.Length - $read)
            if ($n -le 0) { throw 'the file changed while it was being read' }
            $read += $n
        }
        return , $bytes
    } finally { $stream.Dispose() }
}

function Get-Sha([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-', '') } finally { $sha.Dispose() }
}

function Get-TopValue([string]$Text, [string]$Key) {
    # Top-level keys of a save are indented by exactly one tab.
    $m = [regex]::Match($Text, '\n\t"' + $Key + '": "?([^",\r\n]*)')
    if ($m.Success) { return $m.Groups[1].Value }
    return ''
}

# The facts needed to sort a save, or $null when the file is not a complete save.
# A galaxy is recognised by the positions of its star systems: they never change during a game.
function Get-SaveInfo([byte[]]$Bytes) {
    $text = [Text.Encoding]::UTF8.GetString($Bytes)
    if (-not $text.TrimEnd().EndsWith("`n}")) { return $null }
    $day = 0.0
    $inv = [Globalization.CultureInfo]::InvariantCulture
    if (-not [double]::TryParse((Get-TopValue $text 'current_day'), [Globalization.NumberStyles]::Float, $inv, [ref]$day)) { return $null }
    $from = $text.IndexOf("`n`t`t`"systems`": {")
    if ($from -lt 0) { return $null }
    $to = $text.IndexOf("`n`t`t}", $from)
    if ($to -lt 0) { return $null }
    $systems = $text.Substring($from, $to - $from)
    $found = [regex]::Matches($systems,
        '\n\t\t\t"([^"]+)": \{|\n\t\t\t\t"position": \[\s*([-\d.eE+]+),\s*([-\d.eE+]+),\s*([-\d.eE+]+)')
    $name = ''
    $rows = New-Object Collections.Generic.List[string]
    foreach ($m in $found) {
        if ($m.Groups[1].Success) { $name = $m.Groups[1].Value; continue }
        $xyz = foreach ($i in 2..4) { [long][Math]::Round([double]::Parse($m.Groups[$i].Value, $inv)) }
        $rows.Add($name + ':' + ($xyz -join ','))
    }
    if ($rows.Count -eq 0) { return $null }
    $rows.Sort([StringComparer]::Ordinal)
    return @{
        Galaxy = (Get-Sha ([Text.Encoding]::UTF8.GetBytes($rows -join ';'))).Substring(0, 16).ToLower()
        Day    = [int]$day
        Date   = (Get-TopValue $text 'save_date')
        Empire = (Get-TopValue $text 'player_species_id')
        Size   = (Get-TopValue $text 'galaxy_size')
    }
}

# Folders are recognised by their info file, so they can be renamed freely.
function Read-GameFolders {
    foreach ($dir in [IO.Directory]::GetDirectories($ArchiveDir)) {
        $file = Join-Path $dir $InfoName
        if (-not (Test-Path -LiteralPath $file)) { continue }
        $m = [regex]::Match([IO.File]::ReadAllText($file), '"galaxy":\s*"([0-9a-f]+)"')
        if ($m.Success) { $folders[$m.Groups[1].Value] = $dir }
    }
}

function Get-GameFolder($Info) {
    if ($folders.ContainsKey($Info.Galaxy) -and (Test-Path -LiteralPath $folders[$Info.Galaxy])) { return $folders[$Info.Galaxy] }
    $folders.Remove($Info.Galaxy)
    Read-GameFolders   # it may have been renamed while the script was running
    if ($folders.ContainsKey($Info.Galaxy)) { return $folders[$Info.Galaxy] }

    $date = if ($Info.Date -match '^\d{4}-\d\d-\d\d') { $Matches[0] } else { Get-Date -Format 'yyyy-MM-dd' }
    $name = ("$date $($Info.Empire) $($Info.Size)" -replace '[^\w\- ]', '').Trim()
    $dir = Join-Path $ArchiveDir $name
    for ($i = 2; Test-Path -LiteralPath $dir; $i++) { $dir = Join-Path $ArchiveDir "$name ($i)" }
    [void][IO.Directory]::CreateDirectory($dir)
    $json = "{`r`n  `"note`": `"Written by Imperium Save Archiver. You can rename this folder; keep this file, it links the folder to its game.`",`r`n  `"galaxy`": `"$($Info.Galaxy)`"`r`n}`r`n"
    [IO.File]::WriteAllText((Join-Path $dir $InfoName), $json)
    $folders[$Info.Galaxy] = $dir
    Write-Log "New game: $name"
    return $dir
}

function Copy-Save([IO.FileInfo]$File) {
    $modified = $File.LastWriteTime
    $bytes = Read-SaveBytes $File.FullName
    $info = Get-SaveInfo $bytes
    if ($null -eq $info) { throw 'it is not a complete Imperium save' }
    $dir = Get-GameFolder $info
    $day = 'day_{0:D4}' -f $info.Day

    # The same save may be here already, for example from the last time the script ran.
    $hash = $null
    foreach ($old in [IO.Directory]::GetFiles($dir, $day + '_*.json')) {
        if ((New-Object IO.FileInfo($old)).Length -ne $bytes.Length) { continue }
        if ($null -eq $hash) { $hash = Get-Sha $bytes }
        if ((Get-Sha ([IO.File]::ReadAllBytes($old))) -eq $hash) { return }
    }

    $label = if ($File.Name -match '^autosave_\d+\.json$') { 'auto' } else { $File.BaseName }
    $target = Join-Path $dir "${day}_$label.json"
    for ($i = 2; Test-Path -LiteralPath $target; $i++) { $target = Join-Path $dir "${day}_${label}_$i.json" }
    # Write under a temporary name first, so a half-written copy never looks like a save.
    $part = $target + '.part'
    [IO.File]::WriteAllBytes($part, $bytes)
    [IO.File]::SetLastWriteTime($part, $modified)
    [IO.File]::Move($part, $target)
    Write-Log ('Saved {0}\{1}' -f (Split-Path $dir -Leaf), (Split-Path $target -Leaf))
}

function Update-Archive {
    if (-not (Test-Path -LiteralPath $SavesDir)) { return }
    $files = (New-Object IO.DirectoryInfo($SavesDir)).GetFiles('*.json') | Sort-Object LastWriteTimeUtc
    foreach ($file in $files) {
        # The game renames autosave_1 to _2 to _3; the time and size stay, so they identify a save.
        $key = '{0}|{1}' -f $file.LastWriteTimeUtc.Ticks, $file.Length
        if ($done.ContainsKey($key)) { continue }
        # Give the game a moment to finish writing.
        if ([Math]::Abs(([DateTime]::UtcNow - $file.LastWriteTimeUtc).TotalMilliseconds) -lt 150) { continue }
        try {
            Copy-Save $file
            $done[$key] = $true
        } catch {
            # Normal when the game is moving files right now: the next round tries again.
            $failures[$key] = 1 + [int]$failures[$key]
            if ($failures[$key] -ge 20) {
                $done[$key] = $true
                Write-Log "Skipped $($file.Name): $($_.Exception.Message)"
            }
        }
    }
}

function Test-Game { return [bool](Get-Process -Name $GameProcess -ErrorAction SilentlyContinue) }

[void][IO.Directory]::CreateDirectory($ArchiveDir)
$created = $false
$lock = New-Object Threading.Mutex($true, 'ImperiumSaveArchiver', [ref]$created)
if (-not $created) { Write-Host 'The archiver is already running.'; Start-Sleep -Seconds 3; exit }

try {
    Write-Log "Archiver started. Copies go to $ArchiveDir"
    Read-GameFolders
    Update-Archive

    if (-not (Test-Game)) { Write-Host 'Waiting for the game. Start it now, or close this window.' }
    $waited = [Diagnostics.Stopwatch]::StartNew()
    $running = $true
    while (-not (Test-Game)) {
        if ($StartTimeoutSeconds -gt 0 -and $waited.Elapsed.TotalSeconds -gt $StartTimeoutSeconds) {
            Write-Log 'The game did not start.'
            $running = $false
            break
        }
        Start-Sleep -Seconds 1
    }
    if ($running) { Write-Host 'The game is running. This window closes by itself when the game does.' }

    $check = [Diagnostics.Stopwatch]::StartNew()
    while ($running) {
        Update-Archive
        Start-Sleep -Milliseconds $PollMs
        if ($check.Elapsed.TotalSeconds -ge 2) { $running = Test-Game; $check.Restart() }
    }
    Start-Sleep -Milliseconds 300
    Update-Archive   # a save made while quitting
    Write-Log 'Archiver stopped.'
} finally {
    $lock.ReleaseMutex()
    $lock.Dispose()
}
