import os, sys
p = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
print(p if os.path.exists(p) else sys.executable)
