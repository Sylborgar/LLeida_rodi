# Modelo 3D del coche (`car.glb`)

El visor intenta cargar `assets/car.glb`. Si no existe, construye un **coche procedural** (`procedural_car.js`) con las mismas piezas, así que la demo funciona siempre.

Para usar un GLB real:

1. Busca un coche low-poly con licencia **CC0 o CC-BY** (Poly Pizza, Sketchfab con el filtro «Downloadable + CC», Kenney Car Kit…). Tiene que tener las **piezas como mallas separadas**. Si usas uno CC-BY, cita al autor en el README.
2. En Blender, orienta el coche con el **frontal hacia +X**, el techo hacia +Y y el lado derecho hacia +Z (en Blender: frontal hacia +X y techo hacia +Z, porque el exportador glTF pasa Z-up a Y-up). La escala da igual: el visor lo reescala a 4,2 m.
3. Renombra los objetos con los nombres de `PART_TO_MESH` (`src/damage_360/config.py`, exportado a `part_to_mesh.json`):
   `Bumper_F, Bumper_R, Grille, Hood, Roof, Trunk, Windshield, Rear_Window, Plate_F, Plate_R,
   Door_FL, Door_FR, Door_RL, Door_RR, Window_FL, Window_FR, Window_RL, Window_RR,
   Fender_FL, Fender_FR, Quarter_RL, Quarter_RR, Rocker_L, Rocker_R,
   Headlight_L, Headlight_R, Taillight_L, Taillight_R, Mirror_L, Mirror_R,
   Wheel_FL, Wheel_FR, Wheel_RL, Wheel_RR`
   (L = izquierda del conductor, es decir, −Z).
4. Exporta como `car.glb` en esta carpeta. Las piezas que falten no rompen nada: el marcador se coloca igualmente con el rayo contra todo el coche.
