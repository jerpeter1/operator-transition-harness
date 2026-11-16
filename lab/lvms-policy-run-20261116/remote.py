import os,sys,importlib.util,base64,json
from pathlib import Path
ROOT=Path('/Volumes/Projects/Layered Operators Topology Testing');HERE=Path(__file__).resolve().parent
os.environ['GITOPS_PROJECT_ROOT']=str(ROOT);os.environ['GITOPS_RUN_DIR']=str(HERE)
spec=importlib.util.spec_from_file_location('lvms_private_ssh',ROOT/'repos/transition-readiness/lab/serial_ssh_transport.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
def python(source,timeout=90):
 command='printf %s '+base64.b64encode(source.encode()).decode()+' | base64 -d | python3 -'
 result=module.run(command,timeout)
 if result.returncode:raise RuntimeError('Remote phase exit '+str(result.returncode)+': '+result.stderr[-600:])
 return json.loads(result.stdout)
if __name__=='__main__':print(json.dumps(python(sys.stdin.read(),int(sys.argv[1]) if len(sys.argv)>1 else 90),indent=2))
