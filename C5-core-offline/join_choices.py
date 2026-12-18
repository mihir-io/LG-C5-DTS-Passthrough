from advert_read import *
s=base()+'\ndef choices('+source("setting_read.py").split("def choices(")[1].split("def sound_snapshot(")[0]+r'''
system_check()
print(sound_items())
print(choices("eArcSupport"),choices("soundOutput"))
'''
if __name__=="__main__":print(subprocess.check_output(ssh(*sys.argv[1:3]),input=s.encode("ascii"),timeout=19).decode())
