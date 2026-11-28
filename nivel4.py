import json

#Leer datos + cargar json
def cargar_json():
    archivo=open("archivo_prueba.json")
    data=archivo.read()
    estado_coche=json.loads(data)
    return estado_coche

#Calcular taquitos
def neumatico_ok(rueda):
    taquitos= rueda["taquitos"]
    estado=""
    if taquitos > 4:
        estado = "Correcte"
    else:
        if taquitos > 3 :
            estado = "Planificar"
        elif taquitos < 3 and taquitos > 1.6 :
            estado = "Canviar"
        else:
            estado = "Il·legal"
    return estado

def estado_ruebas(estado_coche):
    for rueda,valor in estado_coche.items():
        taco = valor["taquitos"]
        estado = neumatico_ok(valor)
        with open("Informe_coche.txt", "a") as f:
            f.write(estado)
            f.write(" ")
            f.write(rueda)
            f.write(" ")
            f.write(str(taco))
            f.write("\n")
#Generar TXT
def crear_txt():
    f = open("Informe_coche.txt", "a")

#Codigo principal
crear_txt()
estado_coche=cargar_json()
estado_ruebas(estado_coche)
