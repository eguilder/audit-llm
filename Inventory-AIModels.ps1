#requires -Version 5.1
<#
.SYNOPSIS
  Inventory local AI model weights and adapters without loading models.
.EXAMPLE
  .\Inventory-AIModels.ps1
.EXAMPLE
  .\Inventory-AIModels.ps1 -ComfyRoot 'D:\Comfy-Desktop\ComfyUI-Shared' -ExtraModelPath 'E:\AI\models'
.NOTES
  All sizes are logical GiB (1 GiB = 1,073,741,824 bytes).
  Cached revisions and Ollama tags may share data: do not sum rows for disk usage.
  No model is downloaded, executed or deleted. Reports are written to ReportDir.
#>
[CmdletBinding()]
param(
    [string[]]$ComfyRoot = @(),
    [string[]]$ExtraModelPath = @(),
    [string[]]$HuggingFaceRoot = @(),
    [string[]]$OpenWebUIRoot = @(),
    [string[]]$UnslothRoot = @(),
    [string[]]$OllamaRoot = @(),
    [string]$ReportDir = (Join-Path (Get-Location).Path 'AI-Model-Inventory'),
    [switch]$NoOllama
)
$ErrorActionPreference = 'Stop'
$rows = New-Object 'System.Collections.Generic.List[object]'
$shards = New-Object 'System.Collections.Generic.List[object]'
$roots = New-Object 'System.Collections.Generic.List[object]'
$seenRoots = @{}
$seenFiles = @{}
$issues = New-Object 'System.Collections.Generic.List[string]'
function Note([string]$Message) { $issues.Add($Message); Write-Warning $Message }
function Get-EnvPaths([string[]]$Names) {
    foreach ($n in $Names) {
        foreach ($scope in @('Process','User','Machine')) {
            try { $x = [Environment]::GetEnvironmentVariable($n,$scope); if ($x) { $x } } catch {}
        }
    }
}
function Add-Root([string]$App,[string]$Path,[string]$Mode='Files') {
    if (-not $Path) { return }
    try {
        $p = [Environment]::ExpandEnvironmentVariables($Path)
        if (-not (Test-Path -LiteralPath $p -PathType Container)) { return }
        $p = (Get-Item -LiteralPath $p -Force).FullName
        if (-not $seenRoots.ContainsKey($p)) {
            $seenRoots[$p] = $true
            $roots.Add([pscustomobject]@{App=$App;Path=$p;Mode=$Mode})
        }
    } catch { Note "Cannot inspect root: $Path" }
}
function Read-Json([string]$Path) {
    try {
        if ((Test-Path -LiteralPath $Path -PathType Leaf) -and (Get-Item -LiteralPath $Path).Length -lt 16777216) {
            Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
        }
    } catch {}
}
function Field($Object,[string]$Name) {
    if ($null -ne $Object) {
        $p = $Object.PSObject.Properties[$Name]
        if ($null -ne $p) { return $p.Value }
    }
}
# Recognize architecture names, not merely the creator or the container format.
function Get-Family([string]$Text) {
    switch -Regex ($Text) {
        '(?i)flux[ ._-]*2' { return 'FLUX.2' }
        '(?i)krea[ ._-]*2' { return 'Krea 2 (name/metadata)' }
        '(?i)flux[ ._-]*1|flux[ ._-]*dev|flux[ ._-]*schnell|flux[ ._-]*krea' { return 'FLUX.1' }
        '(?i)\bflux\b|fluxtransformer' { return 'FLUX (version unknown)' }
        '(?i)qwen[ ._-]*image' { return 'Qwen-Image' }
        '(?i)illustrious|noobai|pony[ ._-]*(diffusion|v[0-9]|xl)|sdxl|stable[ ._-]*diffusion[ ._-]*xl|stable-diffusion-xl|sd_xl' { return 'SDXL' }
        '(?i)\bsd3\b|sd3[._-]|stable[ ._-]*diffusion[ ._-]*3|sd3transformer' { return 'Stable Diffusion 3' }
        '(?i)sd[ ._-]*2[ ._-]*[01]|stable[ ._-]*diffusion[ ._-]*v?2|sd_v2' { return 'Stable Diffusion 2.x' }
        '(?i)sd[ ._-]*1[ ._-]*[45]|stable[ ._-]*diffusion[ ._-]*v?1|sd_v1|v1-5-pruned' { return 'Stable Diffusion 1.x' }
        '(?i)wan[ ._-]*2[ ._-]*2' { return 'Wan 2.2' }
        '(?i)wan[ ._-]*2[ ._-]*1' { return 'Wan 2.1' }
        '(?i)\bwan\b|wantransformer' { return 'Wan (version unknown)' }
        '(?i)hunyuan[ ._-]*video' { return 'HunyuanVideo' }
        '(?i)hunyuan[ ._-]*image' { return 'HunyuanImage' }
        '(?i)\bltx[ ._-]*2' { return 'LTX-2' }
        '(?i)ltx[ ._-]*video' { return 'LTX-Video' }
        '(?i)z[ ._-]*image' { return 'Z-Image' }
        '(?i)chroma' { return 'Chroma' }
        '(?i)pixart' { return 'PixArt' }
        '(?i)qwen[ ._-]*3[ ._-]*5|qwen3_5' { return 'Qwen 3.5' }
        '(?i)qwen[ ._-]*4' { return 'Qwen 4' }
        '(?i)qwen[ ._-]*3' { return 'Qwen 3' }
        '(?i)qwen[ ._-]*2' { return 'Qwen 2' }
        '(?i)qwen' { return 'Qwen (version unknown)' }
        '(?i)gemma[ ._-]*4' { return 'Gemma 4' }
        '(?i)gemma[ ._-]*3' { return 'Gemma 3' }
        '(?i)gemma' { return 'Gemma' }
        '(?i)deepseek' { return 'DeepSeek' }
        '(?i)mistral|mixtral' { return 'Mistral/Mixtral' }
        '(?i)llama[ ._-]*3' { return 'Llama 3' }
        '(?i)llama' { return 'Llama' }
        '(?i)phi[ ._-]*[234]' { return 'Phi' }
        '(?i)\bclip\b|cliptext|openclip' { return 'CLIP' }
        '(?i)\bt5\b|t5encoder|umt5' { return 'T5' }
        '(?i)\bbert\b|bertmodel' { return 'BERT' }
        default { return 'Unknown' }
    }
}
# Read only the bounded safetensors JSON header, never tensor data or pickle.
function Read-Safetensors([string]$Path) {
    $stream=$null; $reader=$null
    try {
        $stream=[IO.File]::Open($Path,'Open','Read','ReadWrite')
        $reader=New-Object IO.BinaryReader($stream)
        $n=$reader.ReadUInt64()
        if ($n -lt 2 -or $n -gt 67108864 -or $n -gt ($stream.Length-8)) { return $null }
        $s=[Text.Encoding]::UTF8.GetString($reader.ReadBytes([int]$n))
        return ($s | ConvertFrom-Json)
    } catch { return $null }
    finally { if ($reader) {$reader.Dispose()} elseif ($stream) {$stream.Dispose()} }
}
# GGUF v2/v3 metadata reader. Skip arrays (including tokenizer arrays) without
# loading weights. Bound metadata and string sizes to protect against bad files.
function Read-GGString($Reader) {
    $n=$Reader.ReadUInt64()
    if ($n -gt 16777216 -or $n -gt ($Reader.BaseStream.Length-$Reader.BaseStream.Position)) { throw 'Invalid GGUF string' }
    [Text.Encoding]::UTF8.GetString($Reader.ReadBytes([int]$n))
}
function Skip-GGValue($Reader,[uint32]$Type,[int]$Depth=0) {
    if ($Depth -gt 4) { throw 'Nested GGUF arrays too deep' }
    $width=@{0=1;1=1;2=2;3=2;4=4;5=4;6=4;7=1;10=8;11=8;12=8}
    if ($width.ContainsKey([int]$Type)) {
        $null=$Reader.BaseStream.Seek($width[[int]$Type],'Current')
    } elseif ($Type -eq 8) {
        $n=$Reader.ReadUInt64()
        if ($n -gt ($Reader.BaseStream.Length-$Reader.BaseStream.Position)) { throw 'Invalid GGUF string' }
        $null=$Reader.BaseStream.Seek([long]$n,'Current')
    } elseif ($Type -eq 9) {
        $inner=$Reader.ReadUInt32(); $cnt=$Reader.ReadUInt64()
        if ($cnt -gt 10000000) { throw 'Oversized GGUF array' }
        if ($width.ContainsKey([int]$inner)) {
            $null=$Reader.BaseStream.Seek([long]$cnt*$width[[int]$inner],'Current')
        } else {
            for ($i=0; $i -lt $cnt; $i++) { Skip-GGValue $Reader $inner ($Depth+1) }
        }
    } else { throw 'Unknown GGUF metadata type' }
    if ($Reader.BaseStream.Position -gt $Reader.BaseStream.Length) { throw 'Truncated GGUF' }
}
function Read-GGUF([string]$Path) {
    $stream=$null; $reader=$null; $out=@{}
    try {
        $stream=[IO.File]::Open($Path,'Open','Read','ReadWrite')
        $reader=New-Object IO.BinaryReader($stream)
        if ([Text.Encoding]::ASCII.GetString($reader.ReadBytes(4)) -ne 'GGUF') { return $out }
        $v=$reader.ReadUInt32(); if ($v -notin @(2,3)) { return $out }
        $null=$reader.ReadUInt64(); $count=$reader.ReadUInt64()
        if ($count -gt 100000) { return $out }
        for ($i=0; $i -lt $count; $i++) {
            $key=Read-GGString $reader; $type=$reader.ReadUInt32()
            if ($type -eq 8 -and $key -match '^general\.(architecture|name|type|basename|finetune|base_model\.\d+\.name)$|^adapter\.type$') {
                $out[$key]=Read-GGString $reader
            } else { Skip-GGValue $reader $type }
        }
    } catch {} finally { if ($reader) {$reader.Dispose()} elseif ($stream) {$stream.Dispose()} }
    return $out
}
function Get-Variant([string]$Text,[string]$Family) {
    if ($Family -eq 'SDXL') {
        if ($Text -match '(?i)noobai|noob[ ._-]*ai') { return 'NoobAI' }
        if ($Text -match '(?i)illustrious') { return 'Illustrious' }
        if ($Text -match '(?i)pony') { return 'Pony' }
    }
    if ($Family -eq 'FLUX.1') {
        if ($Text -match '(?i)schnell') { return 'Schnell' }
        if ($Text -match '(?i)krea') { return 'Krea' }
        if ($Text -match '(?i)(?:^|[ ._/-])dev(?:$|[ ._/-])') { return 'Dev' }
    }
    return ''
}
function Add-Row($App,$Name,$Role,$Family,$Bytes,$Format,$Path,$Base,$Evidence,$Confidence,$Revision='') {
    $rows.Add([pscustomobject][ordered]@{
        App=$App; Name=$Name; Role=$Role; Family=$Family; Variant=(Get-Variant "$Base $Evidence $Name" $Family)
        GiB=[math]::Round(([double]$Bytes/1GB),3); Bytes=[long]$Bytes
        Format=$Format; TrainingBase=$Base; Confidence=$Confidence; Evidence=$Evidence
        CompatibleLocalModels=''; Revision=$Revision; Path=$Path
    })
}
function Inspect-Weights($App,$Files,[string]$Name,[string]$Revision='') {
    $first=$Files[0]; $path=$first.FullName; $dir=$first.DirectoryName
    $ext=$first.Extension.ToLowerInvariant()
    $role='Model'; $family='Unknown'; $base=''; $ev=''; $conf='Unknown'
    $metaText=''; $keys=@(); $h=$null
    $cfg=Read-Json (Join-Path $dir 'config.json')
    $adapter=Read-Json (Join-Path $dir 'adapter_config.json')
    # A model folder may contain other components; only adapter weights take adapter config.
    if ($dir -match '(?i)[\\/](loras?|lycoris|adapters?)[\\/]|[\\/](loras?|lycoris|adapters?)$' -or
        $first.BaseName -match '(?i)^adapter_model|(?:^|[-_])lora(?:[-_]|$)|lycoris') { $role='LoRA/Adapter' }
    elseif ($dir -match '(?i)[\\/](vae|vae_approx)([\\/]|$)') { $role='VAE' }
    elseif ($dir -match '(?i)[\\/](clip|text_encoders?|clip_vision)([\\/]|$)') { $role='Encoder' }
    elseif ($dir -match '(?i)[\\/](controlnet|t2i_adapter)([\\/]|$)') { $role='ControlNet' }
    elseif ($dir -match '(?i)[\\/](upscale_models|upscalers)([\\/]|$)') { $role='Upscaler' }
    elseif ($dir -match '(?i)[\\/](embeddings|ipadapter|style_models|gligen|hypernetworks)([\\/]|$)') { $role='Auxiliary' }
    if ($ext -eq '.safetensors') {
        $h=Read-Safetensors $path
        if ($h) {
            $m=Field $h '__metadata__'
            $keys=@($h.PSObject.Properties.Name | Where-Object { $_ -ne '__metadata__' })
            if ($keys -match '(?i)(lora_(up|down|a|b)(\.|$)|\.lora_[ab]\.|lora_magnitude_vector|hada_w[12]|lokr_w[12]|\.lora\.(up|down)|\.diff_b$)') { $role='LoRA/Adapter' }
            foreach ($k in @('modelspec.architecture','ss_base_model_version','ss_v2','ss_sd_model_name','ss_pretrained_model_name_or_path','modelspec.implementation','base_model','base_model_name_or_path','architecture')) {
                $v=Field $m $k
                if ($v -and $k -ne 'ss_v2') {
                    $metaText += " $v"
                    if ($k -in @('ss_sd_model_name','ss_pretrained_model_name_or_path','base_model','base_model_name_or_path') -and -not $base) { $base=[string]$v }
                }
                if ($k -eq 'ss_v2' -and [string]$v -eq 'True') { $metaText += ' sd_v2' }
            }
        }
    } elseif ($ext -eq '.gguf') {
        $g=Read-GGUF $path
        $metaText=($g['general.architecture'], $g['general.name'], $g['general.basename'] -join ' ')
        if ($g['general.type'] -eq 'adapter' -or $g['adapter.type']) { $role='LoRA/Adapter' }
        $base=[string]$g['general.base_model.0.name']
    }
    if ($role -eq 'LoRA/Adapter' -and $adapter) {
        $b=Field $adapter 'base_model_name_or_path'
        if ($b) { $base=[string]$b; $metaText += " $b" }
    }
    if ($cfg) {
        $metaText += ' ' + ((Field $cfg 'model_type'), (Field $cfg '_class_name'), (Field $cfg 'architectures') -join ' ')
    }
    # Civitai sidecars can supply the training family for otherwise opaque LoRAs.
    foreach ($side in @("$path.civitai.info", (Join-Path $dir ($first.BaseName+'.civitai.info')), (Join-Path $dir ($first.BaseName+'.json')))) {
        $s=Read-Json $side
        $b=Field $s 'baseModel'
        if (-not $b) { $b=Field (Field $s 'modelVersion') 'baseModel' }
        if ($b) { $metaText += " $b"; if (-not $base -and $role -eq 'LoRA/Adapter') {$base=[string]$b}; break }
    }
    $family=Get-Family $metaText
    if ($family -ne 'Unknown') { $conf='Metadata'; $ev=$metaText.Trim() }
    # Tensor signatures when metadata is missing. Do not equate every transformer with FLUX.
    if ($family -eq 'Unknown' -and $keys.Count) {
        if ($keys -match '(?i)^conditioner\.embedders\.1\.' -and $keys -match '(?i)^model\.diffusion_model\.') {
            $family='SDXL'; $conf='Tensor heuristic'; $ev='SDXL checkpoint conditioner and diffusion-model keys'
        }
        if ($family -eq 'Unknown' -and $keys -match '(?i)(double_blocks|single_blocks|single_transformer_blocks)' -and
            $keys -match '(?i)(img_attn|txt_attn|img_in|txt_in|single_blocks|single_transformer_blocks)') {
            # Similar layouts occur in other architectures; only a tentative hint.
            $ev='Double/single transformer blocks; FLUX-like, not uniquely identifying'
        } elseif ($family -eq 'Unknown' -and $keys -match '(?i)(lora_te2_|text_encoder_2)') {
            # Two encoders alone are not definitive SDXL, so require a UNet signature.
            if ($keys -match '(?i)(lora_unet_.*(down_blocks|up_blocks)|input_blocks|output_blocks)') {
                $family='SDXL'; $conf='Tensor heuristic'; $ev='Two text encoders plus UNet keys'
            }
        }
        if ($family -eq 'Unknown' -and $h) {
            foreach ($k in ($keys | Where-Object { $_ -match '(?i)attn2[._]to_[kv].*(lora_down|lora_a)\.weight$' } | Select-Object -First 10)) {
                $shape=Field (Field $h $k) 'shape'
                if ($shape.Count -eq 2) {
                    switch ([int]$shape[1]) {
                        768 {$family='Stable Diffusion 1.x'}
                        1024 {$family='Stable Diffusion 2.x'}
                        2048 {$family='SDXL'}
                    }
                    if ($family -ne 'Unknown') { $conf='Tensor heuristic'; $ev="UNet cross-attention input width $($shape[1])"; break }
                }
            }
        }
    }
    if ($family -eq 'Unknown') {
        $hint=Get-Family "$Name $($first.Name) $dir"
        if ($hint -ne 'Unknown') { $family=$hint; $conf='Name only'; $ev=("Filename/path hint. " + $ev).Trim() }
    } elseif ($family -match 'version unknown') {
        $hint=Get-Family "$Name $($first.Name) $dir"
        if ($hint -ne 'Unknown' -and $hint -match ('^'+[regex]::Escape(($family -split ' ')[0])+'[ .]') -and $hint -notmatch 'unknown') {
            $family=$hint; $conf='Name only'; $ev="Metadata family; version inferred from name: $metaText"
        }
    }
    if ($role -ne 'LoRA/Adapter') { $base='' }
    $bytes=[long](($Files | Measure-Object Length -Sum).Sum)
    $display=$path
    if ($Files.Count -gt 1) {
        $display=$dir
        $ev=(("$($Files.Count) weight shards. ")+$ev).Trim()
        foreach ($part in $Files) {
            $shards.Add([pscustomobject]@{
                Path=$dir; Name=$Name; Format=$ext.TrimStart('.')
                File=$part.FullName; Bytes=$part.Length
            })
        }
    }
    Add-Row $App $Name $role $family $bytes $ext.TrimStart('.') $display $base $ev $conf $Revision
}
function Scan-Files([string]$App,[string]$Path,[string]$Prefix='', [string]$Revision='') {
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) { return }
    $errors=@()
    $items=@(Get-ChildItem -LiteralPath $Path -Recurse -File -Force -ErrorAction SilentlyContinue -ErrorVariable errors |
       Where-Object { $_.Extension -in @('.safetensors','.gguf','.ckpt','.pt','.pth','.bin','.onnx','.sft','.ggml','.npz') -and
          $_.Name -notmatch '(?i)^(optimizer|scheduler|rng_state|training_args|trainer_state|scaler|events\.out|tokenizer|vocab|merges)' -and
          $_.FullName -notmatch '(?i)[\\/](\.venv|venv|site-packages|node_modules|\.git|__pycache__|blobs)[\\/]' })
    if ($errors.Count) { Note "$Path : $($errors.Count) enumeration errors; inventory may be incomplete." }
    $groups=@{}
    foreach ($f in $items) {
        if ($seenFiles.ContainsKey($f.FullName)) { continue }
        $seenFiles[$f.FullName]=$true
        $name=$f.BaseName
        # HF and GGUF multipart files: keep each quantization/component separate.
        $name=$name -replace '-\d{3,6}-of-\d{3,6}$',''
        $gkey=$f.DirectoryName + '|' + $name + '|' + $f.Extension
        if (-not $groups.ContainsKey($gkey)) { $groups[$gkey]=New-Object 'System.Collections.Generic.List[object]' }
        $groups[$gkey].Add($f)
    }
    foreach ($g in $groups.Values) {
        $file=$g[0]; $name=$file.BaseName -replace '-\d{3,6}-of-\d{3,6}$',''
        if ($Prefix) {
            if ($file.DirectoryName -ne $Path) { $name="$Prefix / $($file.DirectoryName.Substring($Path.Length).TrimStart('\','/')) / $name" }
            else { $name="$Prefix / $name" }
        }
        try { Inspect-Weights $App @($g.ToArray()) $name $Revision } catch { Note "Could not inspect $($file.FullName): $($_.Exception.Message)" }
    }
}
function Scan-HF($Root) {
    foreach ($repo in @(Get-ChildItem -LiteralPath $Root -Directory -Force -ErrorAction SilentlyContinue | Where-Object Name -like 'models--*')) {
        $name=$repo.Name.Substring(8) -replace '--','/'
        $snap=Join-Path $repo.FullName 'snapshots'
        if (Test-Path -LiteralPath $snap) {
            foreach ($rev in @(Get-ChildItem -LiteralPath $snap -Directory -Force -ErrorAction SilentlyContinue)) {
                Scan-Files 'Hugging Face (shared)' $rev.FullName $name $rev.Name
            }
        } else { Scan-Files 'Hugging Face (shared)' $repo.FullName $name }
    }
}
function Scan-Ollama($Root) {
    $man=Join-Path $Root 'manifests'; $blobs=Join-Path $Root 'blobs'
    if (-not (Test-Path -LiteralPath $man)) { return }
    foreach ($f in @(Get-ChildItem -LiteralPath $man -File -Recurse -ErrorAction SilentlyContinue)) {
        try {
            $m=Read-Json $f.FullName; if (-not $m) { continue }
            $name=$f.FullName.Substring($man.Length).TrimStart('\','/') -replace '\\','/'
            $name=$name -replace '/([^/]+)$',':$1'
            $name=$name -replace '^registry\.ollama\.ai/library/',''
            $name=$name -replace '^registry\.ollama\.ai/',''
            $cfg=$null
            if ($m.config.digest) { $cfg=Read-Json (Join-Path $blobs ($m.config.digest -replace ':','-')) }
            $meta=("$($cfg.model_family) $($cfg.model_type) $($cfg.model_families) $name")
            $family=Get-Family $meta; $cf='Manifest/name'; $e=$meta.Trim()
            $sizes=@{}; $adapterLayers=@(); $missing=0
            foreach ($l in @($m.layers)+@($m.config)) {
                if (-not $l.digest -or $l.digest -notmatch '^sha256:[0-9a-f]{64}$') { continue }
                $p=Join-Path $blobs ($l.digest -replace ':','-')
                if (Test-Path -LiteralPath $p -PathType Leaf) { $sizes[$l.digest]=(Get-Item -LiteralPath $p).Length } else { $missing++ }
                if ($l.mediaType -match '\.adapter$') { $adapterLayers+= $l }
            }
            $bytes=[long](($sizes.Values | Measure-Object -Sum).Sum)
            if ($missing) { $e+="; $missing missing blobs" }
            if ($adapterLayers.Count) {$e+="; includes $($adapterLayers.Count) adapter layer(s)"}
            Add-Row 'Ollama (Open WebUI backend)' $name 'Model' $family $bytes 'Ollama manifest' $f.FullName '' $e $cf
            foreach ($l in $adapterLayers) {
                if ($sizes.ContainsKey($l.digest)) {
                    $p=Join-Path $blobs ($l.digest -replace ':','-')
                    Add-Row 'Ollama (Open WebUI backend)' "$name / adapter $($l.digest.Substring(7,12))" 'LoRA/Adapter' $family $sizes[$l.digest] 'Ollama blob' $p $name 'Adapter layer attached to this Ollama tag; included in model total' 'Manifest'
                }
            }
        } catch { Note "Could not read Ollama manifest $($f.FullName): $($_.Exception.Message)" }
    }
}
# Locate conventional ComfyUI installations and model roots.
$comfyCandidates=@($ComfyRoot)+@('D:\Comfy-Desktop\ComfyUI-Shared','D:\ComfyUI','D:\Comfy-Desktop',"$HOME\Documents\ComfyUI","$HOME\ComfyUI","$env:LOCALAPPDATA\ComfyUI","$env:APPDATA\ComfyUI")
try {
    foreach ($d in @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction Stop)) {
        foreach ($x in @(Get-ChildItem -LiteralPath ($d.DeviceID+'\') -Directory -ErrorAction SilentlyContinue | Where-Object Name -match '(?i)comfy')) {
            $comfyCandidates+= $x.FullName
            $comfyCandidates+= @(Get-ChildItem -LiteralPath $x.FullName -Directory -ErrorAction SilentlyContinue | Where-Object Name -match '(?i)comfy' | Select-Object -ExpandProperty FullName)
        }
    }
} catch {}
foreach ($p in ($comfyCandidates | Sort-Object -Unique)) {
    if (-not $p) { continue }
    Add-Root 'ComfyUI' (Join-Path $p 'models')
    if ((Split-Path $p -Leaf) -eq 'models') { Add-Root 'ComfyUI' $p }
    # Common extra_model_paths.yaml syntax: base_path, scalar or | block.
    foreach ($yaml in @((Join-Path $p 'extra_model_paths.yaml'),(Join-Path $p 'extra_model_paths.yml'),(Join-Path $p 'extra_models_config.yaml'))) {
        if (-not (Test-Path -LiteralPath $yaml -PathType Leaf)) {continue}
        $baseDir=$p; $block=$false; $blockIndent=0
        foreach ($line in (Get-Content -LiteralPath $yaml)) {
            if ($line -match '^\s*(#|$)') { continue }
            if ($line -match '^\S') {$baseDir=$p; $block=$false; continue}
            if ($line -match '^\s+base_path\s*:\s*(.+?)\s*$') {
                $baseDir=$Matches[1].Trim().Trim('"',"'")
                $baseDir=[Environment]::ExpandEnvironmentVariables($baseDir)
                if (-not [IO.Path]::IsPathRooted($baseDir)) {$baseDir=Join-Path $p $baseDir}
                $block=$false; continue
            }
            $value=''
            if ($line -match '^(\s+)(checkpoints|loras|diffusion_models|unet|vae|text_encoders|clip|clip_vision|controlnet|embeddings|upscale_models|hypernetworks|ipadapter|style_models)\s*:\s*(.*?)\s*$') {
                $blockIndent=$Matches[1].Length; $value=$Matches[3]; $block=$value -match '^\|[-+]?$'
                if ($block) {continue}
            } elseif ($block -and $line -match '^(\s+)(\S.*)$' -and $Matches[1].Length -gt $blockIndent) { $value=$Matches[2] }
            else {$block=$false; continue}
            $value=($value -replace '\s+#.*$','').Trim().Trim('"',"'")
            if ($value -and $value -notmatch '^\[') {
                $value=[Environment]::ExpandEnvironmentVariables($value)
                if (-not [IO.Path]::IsPathRooted($value)) {$value=Join-Path $baseDir $value}
                Add-Root 'ComfyUI (external)' $value
            }
        }
    }
}
foreach ($p in $ExtraModelPath) { Add-Root 'ComfyUI (external)' $p }
# Hugging Face caches are shared, not exclusively owned by Unsloth.
foreach ($p in @($HuggingFaceRoot)+@("$HOME\.cache\huggingface\hub","$HOME\.unsloth\studio\cache\huggingface\hub")+
    @(Get-EnvPaths @('HF_HUB_CACHE','HUGGINGFACE_HUB_CACHE','TRANSFORMERS_CACHE'))+
    @(Get-EnvPaths @('HF_HOME') | ForEach-Object { Join-Path $_ 'hub' })+
    @(Get-EnvPaths @('XDG_CACHE_HOME') | ForEach-Object { Join-Path $_ 'huggingface\hub' })) {
    if (-not $p) {continue}
    if (Test-Path -LiteralPath (Join-Path $p 'hub') -PathType Container) {$p=Join-Path $p 'hub'}
    Add-Root 'Hugging Face (shared)' $p 'HF'
}
foreach ($p in @($UnslothRoot)+@("$HOME\.unsloth\studio\models","$HOME\.unsloth\studio\outputs","$HOME\.unsloth\studio\data","$HOME\.unsloth\models","$HOME\.unsloth\outputs","$env:LOCALAPPDATA\Unsloth\models","D:\Unsloth\models")) {
    Add-Root 'Unsloth' $p
}
foreach ($p in @($OpenWebUIRoot)+@('D:\OpenWebUI',"$HOME\.open-webui","$env:APPDATA\Open WebUI","$env:LOCALAPPDATA\OpenWebUI","$env:LOCALAPPDATA\Open WebUI")+
    @(Get-EnvPaths @('DATA_DIR','OPEN_WEBUI_DATA_DIR'))) {
    if (-not $p) {continue}
    foreach ($sub in @('cache\embedding\models','cache\huggingface\hub','data\cache\embedding\models','backend\data\cache\embedding\models','data\cache\huggingface\hub','backend\data\cache\huggingface\hub')) {
        $q=Join-Path $p $sub
        if (Test-Path -LiteralPath $q -PathType Container) { Add-Root 'Open WebUI cache' $q 'HF' }
    }
    # Include independently downloaded model files in local data/model directories.
    foreach ($sub in @('models','data\models','backend\data\models','cache','data\cache','backend\data\cache')) {
        $q=Join-Path $p $sub
        if (Test-Path -LiteralPath $q -PathType Container) { Add-Root 'Open WebUI' $q }
    }
    if ($p -in $OpenWebUIRoot) { Add-Root 'Open WebUI (explicit)' $p }
}
if (-not $NoOllama) {
    foreach ($p in @($OllamaRoot)+@('D:\Ollama\models',"$HOME\.ollama\models")+
        @(Get-EnvPaths @('OLLAMA_MODELS'))) {
        if ($p -and (Test-Path -LiteralPath (Join-Path $p 'models\manifests'))) {$p=Join-Path $p 'models'}
        Add-Root 'Ollama (Open WebUI backend)' $p 'Ollama'
    }
}
Write-Host "Discovered $($roots.Count) model roots." -ForegroundColor Cyan
foreach ($r in $roots) {
    Write-Host "Scanning [$($r.App)] $($r.Path)" -ForegroundColor DarkGray
    switch ($r.Mode) {
        'HF' { Scan-HF $r.Path }
        'Ollama' { Scan-Ollama $r.Path }
        default {
            if (@(Get-ChildItem -LiteralPath $r.Path -Directory -ErrorAction SilentlyContinue | Where-Object Name -like 'models--*').Count) {
                Scan-HF $r.Path
            }
            Scan-Files $r.App $r.Path
        }
    }
}
# Architecture compatibility is only a shortlist. Exact target modules, tensor
# shapes, model variant and loader support must still be verified.
$models=@($rows | Where-Object Role -eq 'Model')
$loras=@($rows | Where-Object Role -eq 'LoRA/Adapter')
foreach ($l in $loras) {
    if ($l.Confidence -eq 'Manifest') { $l.CompatibleLocalModels=$l.TrainingBase; continue }
    if ($l.Family -eq 'Unknown' -or $l.Family -match 'version unknown|name/metadata') {
        $l.CompatibleLocalModels='Unknown - inspect model card or training metadata'; continue
    }
    # Keep application-independent candidate names, but never mix text and image model families.
    $c=@($models | Where-Object { $_.Family -eq $l.Family })
    # Training checkpoint filenames are useful evidence, but name matches
    # do not verify a file hash or prove adapter compatibility.
    $exact=@()
    if ($l.TrainingBase) {
        $baseLeaf=($l.TrainingBase -split '[\\/]')[-1] -replace '\.(safetensors|ckpt|gguf|bin)$',''
        $exact=@($c | Where-Object {
            $candidateLeaf=($_.Name -split ' / ')[-1]
            $candidateLeaf -eq $baseLeaf -or $_.Name -eq $baseLeaf
        } | Select-Object -ExpandProperty Name -Unique)
    }
    $same=@($c | Where-Object { $l.Variant -and $_.Variant -eq $l.Variant })
    if ($same.Count) {
        $names=@($same | Select-Object -ExpandProperty Name -Unique | Sort-Object)
        $l.CompatibleLocalModels='Same variant candidates: '+($names -join '; ')
        $other=@($c | Where-Object Variant -ne $l.Variant | Select-Object -ExpandProperty Name -Unique | Sort-Object)
        if ($other.Count) { $l.CompatibleLocalModels+=' | Other same-family (unverified): '+($other -join '; ') }
    } elseif ($c.Count) {
        $names=@($c | Select-Object -ExpandProperty Name -Unique | Sort-Object)
        $l.CompatibleLocalModels='Family only (unverified): '+($names -join '; ')
    }
    else { $l.CompatibleLocalModels='No matching family found locally' }
    if ($exact.Count) { $l.CompatibleLocalModels='Training-base name match: '+($exact -join '; ')+' | '+$l.CompatibleLocalModels }
}
$null=New-Item -Path $ReportDir -ItemType Directory -Force
$ReportDir=(Get-Item -LiteralPath $ReportDir).FullName
$sorted=@($rows | Sort-Object App,Role,Family,Name)
$sorted | Export-Csv -LiteralPath (Join-Path $ReportDir 'all-models.csv') -NoTypeInformation -Encoding UTF8
$shards | Export-Csv -LiteralPath (Join-Path $ReportDir 'weight-shards.csv') -NoTypeInformation -Encoding UTF8
$models | Sort-Object App,Family,Name | Export-Csv -LiteralPath (Join-Path $ReportDir 'models.csv') -NoTypeInformation -Encoding UTF8
$loras | Sort-Object Family,Name | Export-Csv -LiteralPath (Join-Path $ReportDir 'loras.csv') -NoTypeInformation -Encoding UTF8
$roots | Export-Csv -LiteralPath (Join-Path $ReportDir 'scanned-folders.csv') -NoTypeInformation -Encoding UTF8
@('Inventory limitations: sizes are logical GiB; shared blobs/revisions and adapter layers overlap.',
  'Matching model families are candidates, not verified compatibility. Unknowns are not guessed.',
  'Hugging Face caches may be shared across programs; all cached snapshots are listed.',
  'Remote APIs, Docker/WSL-internal storage, incomplete downloads, and arbitrary custom paths not discovered are excluded.',
  'Python pickle checkpoints are never loaded. GGUF and safetensors metadata only.',
  'Scan warnings:') + @($issues.ToArray()) | Set-Content -LiteralPath (Join-Path $ReportDir 'notes.txt') -Encoding UTF8
Write-Host "`n=== MODEL INVENTORY ($($models.Count) models, $($loras.Count) adapters, $($rows.Count) total entries) ===" -ForegroundColor Cyan
$sorted | Select-Object App,Role,Family,Variant,GiB,Name,Confidence | Format-Table -AutoSize -Wrap
if ($loras.Count) {
    Write-Host "`n=== LORA COMPATIBILITY (candidate families, not guaranteed) ===" -ForegroundColor Cyan
    $loras | Sort-Object Family,Name | Select-Object Name,Family,Variant,GiB,TrainingBase,Confidence,CompatibleLocalModels | Format-Table -AutoSize -Wrap
}
Write-Host "`nReports: $ReportDir" -ForegroundColor Green
