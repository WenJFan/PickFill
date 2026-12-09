@echo off
rem Opens the windows for this task set. Close the previous set's windows first.
start "" chrome --new-window "%~dp0set-B\form.html"
start "" chrome --new-window "%~dp0set-B\email.html"
start "" notepad "%~dp0set-B\notes.txt"
start "" "%~dp0set-B\INV-31862.pdf"
