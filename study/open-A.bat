@echo off
rem Opens the windows for this task set. Close the previous set's windows first.
start "" chrome --new-window "%~dp0set-A\form.html"
start "" chrome --new-window "%~dp0set-A\email.html"
start "" notepad "%~dp0set-A\notes.txt"
start "" "%~dp0set-A\INV-20418.pdf"
