Tecnico:
- id (Primary key)
- usuario
- contraseña

Clientes:
- id (PK)
- Nombre
- Apellidos
- Correo electronico
- Model del coche
- Matricula coche

Expediente:
- ID (PK)
- id_cliente (FK)
- Nombre cliente
- Matricula coche

Ahora, mi idea, es que, cuando se suban la fotos, se suban en una tabla, llamada información, que esta este relacionada con el expediente.

Informacion:
- ID (PK)
- id_expediente
- imagenes

Informe
- Id (pk)
- id_expediente (fk)
- id_informacion (fk)
- jsons