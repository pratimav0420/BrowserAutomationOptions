param([string]$pptx, [string]$outDir)
$pp = New-Object -ComObject PowerPoint.Application
$p = $pp.Presentations.Open($pptx, $true, $false, $false)
if (Test-Path $outDir) { Remove-Item "$outDir\*" -Force } else { New-Item -ItemType Directory $outDir | Out-Null }
foreach ($s in $p.Slides) { $s.Export("$outDir\slide-$('{0:D2}' -f $s.SlideIndex).png", "PNG", 1600, 900) }
$p.Close(); $pp.Quit()
