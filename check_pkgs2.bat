@echo off
python -c "import pystray; print('SYSTEM pystray ok', pystray.__version__)" 2>&1
echo.
echo --- PIL ---
python -c "import PIL; print('SYSTEM PIL ok', PIL.__version__)" 2>&1
