@echo off
setlocal
rem Build OCR-PDF.exe from gui\OcrGui.cs (close the running app first)
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /target:winexe /out:"%~dp0OCR-PDF.exe" /r:System.Windows.Forms.dll /r:System.Drawing.dll "%~dp0gui\OcrGui.cs"
exit /b %errorlevel%
