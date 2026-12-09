Add-Type -AssemblyName System.Drawing

$width = 592
$height = 266
$outputPath = Join-Path $PSScriptRoot 'hmi_setpoint_shapping.png'
$bitmap = New-Object System.Drawing.Bitmap($width, $height)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::ClearTypeGridFit

$blue = [System.Drawing.Color]::FromArgb(0, 44, 95)
$darkBlue = [System.Drawing.Color]::FromArgb(0, 31, 67)
$yellow = [System.Drawing.Color]::FromArgb(255, 221, 0)
$alarmRed = [System.Drawing.Color]::FromArgb(183, 35, 38)
$white = [System.Drawing.Color]::White
$softGray = [System.Drawing.Color]::FromArgb(230, 235, 239)

try {
    $graphics.Clear($darkBlue)

    $panelRect = [System.Drawing.Rectangle]::new(10, 10, 572, 246)
    $panelBrush = New-Object System.Drawing.SolidBrush($white)
    $graphics.FillRectangle($panelBrush, $panelRect)
    $panelBrush.Dispose()
    $panelBorder = New-Object System.Drawing.Pen($yellow, 3)
    $graphics.DrawRectangle($panelBorder, $panelRect)
    $panelBorder.Dispose()

    $alarmBrush = New-Object System.Drawing.SolidBrush($alarmRed)
    $graphics.FillRectangle($alarmBrush, 13, 13, 566, 18)
    $alarmBrush.Dispose()
    $headerBrush = New-Object System.Drawing.SolidBrush($blue)
    $graphics.FillRectangle($headerBrush, 13, 31, 566, 75)
    $headerBrush.Dispose()

    $titleFont = New-Object System.Drawing.Font('Segoe UI', 18, [System.Drawing.FontStyle]::Bold)
    $subtitleFont = New-Object System.Drawing.Font('Segoe UI', 16, [System.Drawing.FontStyle]::Bold)
    $instructionFont = New-Object System.Drawing.Font('Segoe UI', 16, [System.Drawing.FontStyle]::Bold)
    $alarmFont = New-Object System.Drawing.Font('Segoe UI', 9, [System.Drawing.FontStyle]::Bold)
    $whiteBrush = New-Object System.Drawing.SolidBrush($white)
    $grayBrush = New-Object System.Drawing.SolidBrush($softGray)

    $titleFormat = New-Object System.Drawing.StringFormat
    $titleFormat.Alignment = [System.Drawing.StringAlignment]::Center
    $titleFormat.LineAlignment = [System.Drawing.StringAlignment]::Center
    $graphics.DrawString('ALARMA DE PROCESO', $alarmFont, $whiteBrush, [System.Drawing.RectangleF]::new(0, 13, $width, 18), $titleFormat)
    $graphics.DrawString('Presion de Shapping Bajo Set Point', $titleFont, $whiteBrush, [System.Drawing.RectangleF]::new(0, 40, $width, 28), $titleFormat)
    $graphics.DrawString('Tambor', $subtitleFont, $grayBrush, [System.Drawing.RectangleF]::new(184, 74, 112, 25), $titleFormat)
    $drumField = [System.Drawing.Rectangle]::new(306, 73, 72, 27)
    $drumFieldBrush = New-Object System.Drawing.SolidBrush($blue)
    $graphics.FillRectangle($drumFieldBrush, $drumField)
    $drumFieldBrush.Dispose()
    $drumFieldBorder = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(50, 230, 235, 239), 1)
    $graphics.DrawRectangle($drumFieldBorder, $drumField)
    $drumFieldBorder.Dispose()

    $instructions = @('Pase a Manual', 'Llamar a Mecatronico')
    for ($index = 0; $index -lt $instructions.Count; $index++) {
        $top = 139 + ($index * 48)
        $rowBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(236, 240, 243))
        $graphics.FillRectangle($rowBrush, 35, $top, 522, 38)
        $rowBrush.Dispose()
        $markerBrush = New-Object System.Drawing.SolidBrush($(if ($index -eq 2) { $alarmRed } else { $yellow }))
        $graphics.FillRectangle($markerBrush, 35, $top, 8, 38)
        $markerBrush.Dispose()
        $graphics.DrawString($instructions[$index], $instructionFont, (New-Object System.Drawing.SolidBrush($blue)), [System.Drawing.RectangleF]::new(51, $top + 6, 490, 26), $titleFormat)
    }

    $titleFormat.Dispose()
    $whiteBrush.Dispose()
    $grayBrush.Dispose()
    $titleFont.Dispose()
    $subtitleFont.Dispose()
    $instructionFont.Dispose()
    $alarmFont.Dispose()

    $bitmap.Save($outputPath, [System.Drawing.Imaging.ImageFormat]::Png)
    Write-Output $outputPath
}
finally {
    $graphics.Dispose()
    $bitmap.Dispose()
}
