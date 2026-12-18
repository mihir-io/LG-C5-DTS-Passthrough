"""No input, sound, EDID or playback commands on return. Only an operator hold and abort."""
from cable_probe import run,sys
if __name__=="__main__":run(*sys.argv[1:],join=True,autonomous=True)
