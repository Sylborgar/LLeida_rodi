import json
#Sacar info archivo okey
'''estado_coche=open("archivo_prueba.json")
print(estado_coche.read())'''
#Leer datos + cargar json
archivo=open("archivo_prueba.json")
data=archivo.read()
estado_coche=json.loads(data)
for clave,valor in estado_coche.items():
    print(clave)
    for clave2, valor2 in valor.items():
        print(f"{clave2}: {valor2}")
    print()