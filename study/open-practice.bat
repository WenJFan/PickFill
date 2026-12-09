@echo off
rem Opens the windows for this task set. Close the previous set's windows first.
start "" chrome --new-window "%~dp0practice\form.html"
start "" chrome --new-window "%~dp0practice\email.html"
start "" notepad "%~dp0practice\notes.txt"
