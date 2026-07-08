import trimesh
import numpy as np

def align_vectors(vector, target):
    # Just check if trimesh has align_vectors
    try:
        matrix = trimesh.geometry.align_vectors(vector, target)
        print("Success:", matrix)
    except AttributeError:
        print("No align_vectors in trimesh.geometry")

align_vectors([0, 1, 0], [0, 0, -1])
