@echo off
setlocal
rem 0.1.77 (84b1e8307f54) + PR #7983 nvfp4 KV, CUDA 12.6, q4_lite, sm_89
call "<VS2022>\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 goto vcfail

set "CUDA_PATH=<CUDA_12_6>"
set "CUDA_PATH_V12_6=%CUDA_PATH%"
set "PATH=%CUDA_PATH%\bin;%PATH%"

set "SDKVER=10.0.26100.0"
set "SDKBIN=<WINSDK>\bin\%SDKVER%\x64"
set "PATH=%SDKBIN%;%PATH%"
set "CMAKE_MT=%SDKBIN%\mt.exe"
set "SDKINC=<WINSDK>\Include\%SDKVER%"
set "SDKLIB=<WINSDK>\Lib\%SDKVER%"
set "INCLUDE=%SDKINC%\ucrt;%SDKINC%\um;%SDKINC%\shared;%SDKINC%\winrt;%INCLUDE%"
set "LIB=%SDKLIB%\ucrt\x64;%SDKLIB%\um\x64;%LIB%"

set "VSROOT=<VS2022>\Common7\IDE\CommonExtensions\Microsoft\CMake"
set "NINJA=%VSROOT%\Ninja\ninja.exe"
set "CMAKE=%VSROOT%\CMake\bin\cmake.exe"
set "SRC=<QWEN4_ROOT>\src-0177\Strata-84b1e8307f54\engine"

cd /d "%SRC%"
if errorlevel 1 goto cdfail

echo === configure 0.1.77+nvfp4 (q4_lite, CUDA 12.6, sm_89, window 8) ===
"%CMAKE%" -S . -B build-nvfp4 -G Ninja -DCMAKE_BUILD_TYPE=Release -DSTRATA_GEOMETRY=q4_lite -DSTRATA_ENABLE_CUDA=ON -DSTRATA_Q6K_EXPERTS=ON -DSTRATA_NATIVE_EXPERTS=ON -DSTRATA_BUILD_TESTS=OFF -DCMAKE_CUDA_ARCHITECTURES=89 -DSTRATA_WINDOW_MAX_T=8 -DCMAKE_CUDA_COMPILER="C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v12.6/bin/nvcc.exe" -DCMAKE_MAKE_PROGRAM="%NINJA%"
if errorlevel 1 goto cfgfail

echo === building strata (CUDA 12.6) ===
"%CMAKE%" --build build-nvfp4 --target strata -j 10
if errorlevel 1 goto buildfail

echo === done ===
dir build-nvfp4\strata.exe
exit /b 0

:vcfail
echo vcvars64 failed
exit /b 1
:cdfail
echo cd failed
exit /b 1
:cfgfail
echo CONFIGURE FAILED
exit /b 1
:buildfail
echo BUILD FAILED
exit /b 1
