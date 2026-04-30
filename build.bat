@echo off
chcp 65001 >nul 2>&1
echo =========================================
echo   Voice Type 客户端打包脚本
echo =========================================
echo.

pip install pyinstaller --quiet 2>nul

echo 正在打包...
pyinstaller voice-type.spec --clean --noconfirm

if %ERRORLEVEL% EQU 0 (
    echo.
    echo =========================================
    echo   打包完成！
    echo   exe 位置: dist\voice-type.exe
    echo.
    echo   使用方法:
    echo   1. 把 dist\voice-type.exe 复制到任意目录
    echo   2. 在同目录放 config.json:
    echo      {"relay_server": "ws://49.232.193.126:8766/relay"}
    echo   3. 双击 voice-type.exe 启动
    echo =========================================
) else (
    echo.
    echo 艹！打包失败了，检查上面的错误信息！
)

pause
