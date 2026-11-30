import sys
import trimesh

source = sys.argv[1]
target = sys.argv[2]
scene = trimesh.load(source, force='scene')
meshes = [g for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh)]
if not meshes:
    raise RuntimeError('No mesh geometry found')
combined = trimesh.util.concatenate(meshes)
combined.export(target, file_type='obj')
print(f'Exported {len(meshes)} mesh(es) to {target}')
print(f'Vertices: {len(combined.vertices)}, Faces: {len(combined.faces)}')
