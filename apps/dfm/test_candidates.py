import trimesh
import trimesh.transformations as tf
import numpy as np

def generate_candidate_rotations(mesh):
    candidates = [{"rx": 0.0, "ry": 0.0, "rz": 0.0}]
    
    normals = np.round(mesh.face_normals, decimals=3)
    unique_normals, inverse_indices = np.unique(normals, axis=0, return_inverse=True)
    
    area_sums = np.zeros(len(unique_normals))
    np.add.at(area_sums, inverse_indices, mesh.area_faces)
    
    sorted_indices = np.argsort(area_sums)[::-1]
    
    top_n = 6
    best_normals = unique_normals[sorted_indices[:top_n]]
    
    target_down = np.array([0.0, 0.0, -1.0])
    seen = {(0.0, 0.0, 0.0)}
    
    for n in best_normals:
        norm = np.linalg.norm(n)
        if norm < 1e-6:
            continue
        n_unit = n / norm
        
        matrix = trimesh.geometry.align_vectors(n_unit, target_down)
        angles = tf.euler_from_matrix(matrix, 'sxyz')
        rx, ry, rz = np.degrees(angles)
        
        rx_r = round(rx) % 360
        ry_r = round(ry) % 360
        rz_r = round(rz) % 360
        
        key = (rx_r, ry_r, rz_r)
        if key not in seen:
            seen.add(key)
            candidates.append({"rx": float(rx_r), "ry": float(ry_r), "rz": float(rz_r)})
            
    print("Candidates:", candidates)

mesh = trimesh.creation.box()
generate_candidate_rotations(mesh)

