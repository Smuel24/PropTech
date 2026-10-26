# Comparativo de optimizaciones de base de datos

Generado con `backend/database/rds/benchmark/benchmark.py` el
2026-10-26. Se mide **la misma consulta** antes y después de
cada optimización con `EXPLAIN (ANALYZE, BUFFERS)`. El tiempo es la **mediana
de 7 ejecuciones**, después de una de calentamiento, para que el
caché no favorezca a ninguno de los dos estados.

## Entorno

- PostgreSQL 18.1 local, con el mismo esquema de las migraciones
  `0001`–`0003` que está en RDS.
- **Datos:** los anuncios reales del 2026-10-25 más copias sintéticas, con
  coordenadas, precio y fechas perturbados al azar (`benchmark.py sembrar`).
  Con solo los ~1.000 anuncios reales, todas las consultas tardan menos de
  1 ms y la diferencia no se ve. Este es el volumen esperado tras unos meses
  de corridas diarias con los topes normales.

| Tabla / vista | Filas |
|---|---:|
| `edificios` | 100.793 |
| `inmuebles` | 101.062 |
| `anuncios_raw` | 101.078 |
| `hecho_publicaciones` | 1.599.290 |
| `mv_precio_m2_zona` | 448 |
| `mv_evolucion_mensual` | 4.642 |

Parámetros usados: zona `Ditaires`
(Itagüí), `venta` de
`apartamento`; barrios comparados:
`Ditaires`, `Prado`, `Lorena`.

## Optimización 1: índices (migración `0002_indices`)

**Antes:** el esquema sin los índices de `0002` (se borran dentro de una
transacción que después se revierte). **Después:** con los índices.

| Consulta | Sin índices | Con índices | Mejora | Plan antes | Plan después |
|---|---:|---:|---:|---|---|
| Edificio más cercano (DedupeAndPersist, por cada anuncio) | 56,602 ms | 0,131 ms | **432×** | Seq Scan `edificios` | Index Scan `ix_edificios_coordenadas` |
| Candidatos a mismo apartamento en un edificio (DedupeAndPersist, simplificada) | 9,592 ms | 0,030 ms | **320×** | Seq Scan `inmuebles`<br>Index Scan `anuncios_raw_portal_listing_id_operacion_key` | Index Scan `ix_inmuebles_edificio`<br>Index Scan `anuncios_raw_portal_listing_id_operacion_key` |
| Buscador de anuncios por zona y rango de precio (/anuncios) | 82,545 ms | 0,047 ms | **1.756×** | Seq Scan `anuncios_raw` | Index Scan `ix_anuncios_raw_busqueda` |
| Serie diaria del hecho para una zona | 212,157 ms | 27,895 ms | **7,6×** | Seq Scan `hecho_publicaciones` | Bitmap Heap Scan `hecho_publicaciones`<br>Bitmap Index Scan `ix_hecho_zona_fecha` |
| Búsqueda difusa de dirección (pg_trgm) | 305,862 ms | 133,318 ms | **2,3×** | Seq Scan `anuncios_raw` | Bitmap Heap Scan `anuncios_raw`<br>Bitmap Index Scan `ix_anuncios_raw_direccion_trgm` |

Sin índices, Postgres lee **la tabla completa** (`Seq Scan`) para encontrar
unas pocas filas. Con índices, va directo a ellas (`Index Scan` o
`Bitmap Index Scan`). La búsqueda del edificio más cercano y la de candidatos
a duplicado se ejecutan **por cada anuncio** que carga el batch, así que la
mejora se multiplica por unos 10 mil anuncios al día.

La búsqueda difusa mejora menos porque los datos sintéticos **repiten** las
~1.000 direcciones reales unas 100 veces cada una: muchas filas se parecen a
la dirección buscada y el índice no puede descartar casi ninguna. Con
direcciones reales, que casi no se repiten, el índice GIN es más selectivo.

Los tiempos varían unos milisegundos entre corridas; lo que se mantiene es el
orden de magnitud y el cambio de plan.

## Optimización 2: vistas materializadas (migración `0003_vistas_mercado`)

**Antes:** la consulta del endpoint calculada sobre las tablas en cada
petición (es la definición de la vista, leída con `pg_get_viewdef`), con los
índices de `0002` ya puestos. **Después:** se lee la vista materializada, que
se recalcula una vez al día al final del batch.

| Consulta | Calculada en cada consulta | Vista materializada | Mejora | Plan antes | Plan después |
|---|---:|---:|---:|---|---|
| Precio/m² por barrio de una ciudad (/zonas/precio-m2) | 32,476 ms | 0,053 ms | **613×** | Index Scan `dim_ubicacion_ciudad_barrio_key`<br>Index Scan `dim_tipo_inmueble_pkey`<br>Index Only Scan `ix_anuncios_raw_last_seen`<br>Bitmap Heap Scan `anuncios_raw`<br>Bitmap Index Scan `ix_anuncios_raw_last_seen` | Bitmap Heap Scan `mv_precio_m2_zona`<br>Bitmap Index Scan `ix_mv_precio_m2_zona_ciudad` |
| Evolución mensual de un barrio (/zonas/{barrio}/evolucion) | 2.760,109 ms | 0,105 ms | **26.287×** | Index Scan `dim_tipo_inmueble_pkey`<br>Seq Scan `hecho_publicaciones`<br>Seq Scan `dim_tiempo`<br>Seq Scan `dim_ubicacion` | Bitmap Heap Scan `mv_evolucion_mensual`<br>Bitmap Index Scan `ix_mv_evolucion_mensual_barrio` |
| Comparar 3 barrios (/comparar) | 31,124 ms | 0,141 ms | **221×** | Index Scan `dim_tipo_inmueble_pkey`<br>Index Only Scan `ix_anuncios_raw_last_seen`<br>Bitmap Heap Scan `anuncios_raw`<br>Bitmap Index Scan `ix_anuncios_raw_last_seen`<br>Index Scan `dim_ubicacion_pkey` | Index Scan `ix_mv_precio_m2_zona_ciudad` |

La mediana (`percentile_cont`) obliga a ordenar todos los precios de cada
zona y deduplicar por inmueble. La vista hace ese trabajo **una vez al día**,
y cada consulta de la API lee unas pocas filas ya resumidas, por índice. El
costo se traslada al `REFRESH MATERIALIZED VIEW CONCURRENTLY` del batch
nocturno, que no bloquea las lecturas.

## Planes de ejecución

<details>
<summary>Edificio más cercano (DedupeAndPersist, por cada anuncio)</summary>

**Antes** (56,602 ms)

```
Limit (actual rows=1.00 loops=1)
  Buffers: shared hit=1042
  ->  Sort (actual rows=1.00 loops=1)
        Sort Key: (('12742000'::double precision * asin(LEAST('1'::double precision, sqrt((power(sin((radians(('6.160118396672468'::double precision - latitud)) / '2'::double precision)), '2'::double precision) + ((cos(radians(latitud)) * '0.9942258977325061'::double precision) * power(sin((radians(('-75.61532175649228'::double precision - longitud)) / '2'::double precision)), '2'::double precision))))))))
        Sort Method: top-N heapsort  Memory: 25kB
        Buffers: shared hit=1042
        ->  Gather (actual rows=4.00 loops=1)
              Workers Planned: 1
              Workers Launched: 1
              Buffers: shared hit=1042
              ->  Parallel Seq Scan on edificios (actual rows=2.00 loops=2)
                    Filter: ((latitud >= '6.159818396672468'::double precision) AND (latitud <= '6.160418396672468'::double precision) AND (longitud >= '-75.61562175649227'::double precision) AND (longitud <= '-75.61502175649228'::double precision) AND (('12742000'::double precision * asin(LEAST('1'::double precision, sqrt((power(sin((radians(('6.160118396672468'::double precision - latitud)) / '2'::double precision)), '2'::double precision) + ((cos(radians(latitud)) * '0.9942258977325061'::double precision) * power(sin((radians(('-75.61532175649228'::double precision - longitud)) / '2'::double precision)), '2'::double precision))))))) <= '30'::double precision))
                    Rows Removed by Filter: 50394
                    Buffers: shared hit=1042
```

**Después** (0,131 ms)

```
Limit (actual rows=1.00 loops=1)
  Buffers: shared hit=13
  ->  Sort (actual rows=1.00 loops=1)
        Sort Key: (('12742000'::double precision * asin(LEAST('1'::double precision, sqrt((power(sin((radians(('6.160118396672468'::double precision - latitud)) / '2'::double precision)), '2'::double precision) + ((cos(radians(latitud)) * '0.9942258977325061'::double precision) * power(sin((radians(('-75.61532175649228'::double precision - longitud)) / '2'::double precision)), '2'::double precision))))))))
        Sort Method: top-N heapsort  Memory: 25kB
        Buffers: shared hit=13
        ->  Index Scan using ix_edificios_coordenadas on edificios (actual rows=4.00 loops=1)
              Index Cond: ((latitud >= '6.159818396672468'::double precision) AND (latitud <= '6.160418396672468'::double precision) AND (longitud >= '-75.61562175649227'::double precision) AND (longitud <= '-75.61502175649228'::double precision))
              Filter: (('12742000'::double precision * asin(LEAST('1'::double precision, sqrt((power(sin((radians(('6.160118396672468'::double precision - latitud)) / '2'::double precision)), '2'::double precision) + ((cos(radians(latitud)) * '0.9942258977325061'::double precision) * power(sin((radians(('-75.61532175649228'::double precision - longitud)) / '2'::double precision)), '2'::double precision))))))) <= '30'::double precision)
              Rows Removed by Filter: 3
              Index Searches: 1
              Buffers: shared hit=13
```

</details>

<details>
<summary>Candidatos a mismo apartamento en un edificio (DedupeAndPersist, simplificada)</summary>

**Antes** (9,592 ms)

```
Limit (actual rows=1.00 loops=1)
  Buffers: shared hit=1044
  ->  Nested Loop Anti Join (actual rows=1.00 loops=1)
        Join Filter: (a.inmueble_id = i.id)
        Buffers: shared hit=1044
        ->  Seq Scan on inmuebles i (actual rows=1.00 loops=1)
              Filter: ((edificio_id = 10099999) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1))
              Rows Removed by Filter: 101061
              Buffers: shared hit=1041
        ->  Index Scan using anuncios_raw_portal_listing_id_operacion_key on anuncios_raw a (actual rows=0.00 loops=1)
              Index Cond: (portal = 'otro-portal'::text)
              Index Searches: 1
              Buffers: shared hit=3
Planning:
  Buffers: shared hit=8
```

**Después** (0,030 ms)

```
Limit (actual rows=1.00 loops=1)
  Buffers: shared hit=7
  ->  Nested Loop Anti Join (actual rows=1.00 loops=1)
        Join Filter: (a.inmueble_id = i.id)
        Buffers: shared hit=7
        ->  Index Scan using ix_inmuebles_edificio on inmuebles i (actual rows=1.00 loops=1)
              Index Cond: ((edificio_id = 10099999) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1))
              Index Searches: 1
              Buffers: shared hit=4
        ->  Index Scan using anuncios_raw_portal_listing_id_operacion_key on anuncios_raw a (actual rows=0.00 loops=1)
              Index Cond: (portal = 'otro-portal'::text)
              Index Searches: 1
              Buffers: shared hit=3
Planning:
  Buffers: shared hit=18
```

</details>

<details>
<summary>Buscador de anuncios por zona y rango de precio (/anuncios)</summary>

**Antes** (82,545 ms)

```
Limit (actual rows=20.00 loops=1)
  Buffers: shared hit=5902 read=1429
  ->  Gather Merge (actual rows=20.00 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=5902 read=1429
        ->  Sort (actual rows=6.67 loops=3)
              Sort Key: precio
              Sort Method: top-N heapsort  Memory: 29kB
              Buffers: shared hit=5902 read=1429
              Worker 0:  Sort Method: quicksort  Memory: 25kB
              Worker 1:  Sort Method: quicksort  Memory: 25kB
              ->  Parallel Seq Scan on anuncios_raw (actual rows=297.33 loops=3)
                    Filter: ((precio >= 425759219) AND (precio <= 508005294) AND (ubicacion_id = 205) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1))
                    Rows Removed by Filter: 33395
                    Buffers: shared hit=5826 read=1429
```

**Después** (0,047 ms)

```
Limit (actual rows=20.00 loops=1)
  Buffers: shared hit=24
  ->  Index Scan using ix_anuncios_raw_busqueda on anuncios_raw (actual rows=20.00 loops=1)
        Index Cond: ((ubicacion_id = 205) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1) AND (precio >= 425759219) AND (precio <= 508005294))
        Index Searches: 1
        Buffers: shared hit=24
```

</details>

<details>
<summary>Serie diaria del hecho para una zona</summary>

**Antes** (212,157 ms)

```
Finalize GroupAggregate (actual rows=309.00 loops=1)
  Group Key: fecha_id
  Buffers: shared hit=7251 read=13319
  ->  Gather Merge (actual rows=915.00 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=7251 read=13319
        ->  Sort (actual rows=305.00 loops=3)
              Sort Key: fecha_id
              Sort Method: quicksort  Memory: 44kB
              Buffers: shared hit=7251 read=13319
              Worker 0:  Sort Method: quicksort  Memory: 44kB
              Worker 1:  Sort Method: quicksort  Memory: 43kB
              ->  Partial HashAggregate (actual rows=305.00 loops=3)
                    Group Key: fecha_id
                    Batches: 1  Memory Usage: 192kB
                    Buffers: shared hit=7237 read=13319
                    Worker 0:  Batches: 1  Memory Usage: 192kB
                    Worker 1:  Batches: 1  Memory Usage: 192kB
                    ->  Parallel Seq Scan on hecho_publicaciones (actual rows=9344.33 loops=3)
                          Filter: ((ubicacion_id = 205) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1))
                          Rows Removed by Filter: 523752
                          Buffers: shared hit=7237 read=13319
```

**Después** (27,895 ms)

```
Sort (actual rows=309.00 loops=1)
  Sort Key: fecha_id
  Sort Method: quicksort  Memory: 39kB
  Buffers: shared hit=1569
  ->  HashAggregate (actual rows=309.00 loops=1)
        Group Key: fecha_id
        Batches: 1  Memory Usage: 192kB
        Buffers: shared hit=1569
        ->  Bitmap Heap Scan on hecho_publicaciones (actual rows=28033.00 loops=1)
              Recheck Cond: ((ubicacion_id = 205) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1))
              Heap Blocks: exact=1535
              Buffers: shared hit=1569
              ->  Bitmap Index Scan on ix_hecho_zona_fecha (actual rows=28036.00 loops=1)
                    Index Cond: ((ubicacion_id = 205) AND (operacion = 'venta'::text) AND (tipo_inmueble_id = 1))
                    Index Searches: 1
                    Buffers: shared hit=34
```

</details>

<details>
<summary>Búsqueda difusa de dirección (pg_trgm)</summary>

**Antes** (305,862 ms)

```
Limit (actual rows=5.00 loops=1)
  Buffers: shared hit=6672 read=583
  ->  Sort (actual rows=5.00 loops=1)
        Sort Key: (similarity(direccion_normalizada, 'calle 47a # 6ab'::text)) DESC
        Sort Method: top-N heapsort  Memory: 25kB
        Buffers: shared hit=6672 read=583
        ->  Seq Scan on anuncios_raw (actual rows=4512.00 loops=1)
              Filter: (direccion_normalizada % 'calle 47a # 6ab'::text)
              Rows Removed by Filter: 96566
              Buffers: shared hit=6672 read=583
```

**Después** (133,318 ms)

```
Limit (actual rows=5.00 loops=1)
  Buffers: shared hit=2318
  ->  Sort (actual rows=5.00 loops=1)
        Sort Key: (similarity(direccion_normalizada, 'calle 47a # 6ab'::text)) DESC
        Sort Method: top-N heapsort  Memory: 25kB
        Buffers: shared hit=2318
        ->  Bitmap Heap Scan on anuncios_raw (actual rows=4512.00 loops=1)
              Recheck Cond: (direccion_normalizada % 'calle 47a # 6ab'::text)
              Rows Removed by Index Recheck: 12690
              Heap Blocks: exact=2242
              Buffers: shared hit=2318
              ->  Bitmap Index Scan on ix_anuncios_raw_direccion_trgm (actual rows=17227.00 loops=1)
                    Index Cond: (direccion_normalizada % 'calle 47a # 6ab'::text)
                    Index Searches: 1
                    Buffers: shared hit=76
Planning:
  Buffers: shared hit=1
```

</details>

<details>
<summary>Precio/m² por barrio de una ciudad (/zonas/precio-m2)</summary>

**Antes** (32,476 ms)

```
GroupAggregate (actual rows=31.00 loops=1)
  Group Key: u.barrio, v.ubicacion_id, v.tipo_inmueble_id
  Buffers: shared hit=3899
  ->  Incremental Sort (actual rows=573.00 loops=1)
        Sort Key: u.barrio, v.ubicacion_id, v.tipo_inmueble_id
        Presorted Key: u.barrio
        Full-sort Groups: 9  Sort Method: quicksort  Average Memory: 27kB  Peak Memory: 27kB
        Pre-sorted Groups: 12  Sort Method: quicksort  Average Memory: 25kB  Peak Memory: 25kB
        Buffers: shared hit=3899
        ->  Nested Loop (actual rows=573.00 loops=1)
              Join Filter: (u.id = v.ubicacion_id)
              Rows Removed by Join Filter: 199527
              Buffers: shared hit=3899
              ->  Index Scan using dim_ubicacion_ciudad_barrio_key on dim_ubicacion u (actual rows=58.00 loops=1)
                    Index Cond: (ciudad = 'Itagüí'::text)
                    Index Searches: 1
                    Buffers: shared hit=45
              ->  Materialize (actual rows=3450.00 loops=58)
                    Storage: Memory  Maximum Storage: 248kB
                    Buffers: shared hit=3854
                    ->  Nested Loop (actual rows=3450.00 loops=1)
                          Join Filter: (t.id = v.tipo_inmueble_id)
                          Rows Removed by Join Filter: 3160
                          Buffers: shared hit=3854
                          ->  Index Scan using dim_tipo_inmueble_pkey on dim_tipo_inmueble t (actual rows=1.00 loops=1)
                                Filter: (nombre = 'apartamento'::text)
                                Rows Removed by Filter: 3
                                Index Searches: 1
                                Buffers: shared hit=2
                          ->  Subquery Scan on v (actual rows=6610.00 loops=1)
                                Filter: (v.operacion = 'venta'::text)
                                Buffers: shared hit=3852
                                ->  Unique (actual rows=6610.00 loops=1)
                                      Buffers: shared hit=3852
                                      InitPlan 2
                                        ->  Result (actual rows=1.00 loops=1)
                                              Buffers: shared hit=3
                                              InitPlan 1
                                                ->  Limit (actual rows=1.00 loops=1)
                                                      Buffers: shared hit=3
                                                      ->  Index Only Scan Backward using ix_anuncios_raw_last_seen on anuncios_raw (actual rows=1.00 loops=1)
                                                            Heap Fetches: 0
                                                            Index Searches: 1
                                                            Buffers: shared hit=3
                                      ->  Sort (actual rows=6626.00 loops=1)
                                            Sort Key: a.inmueble_id, a.last_seen DESC, a.scraped_at DESC
                                            Sort Method: quicksort  Memory: 607kB
                                            Buffers: shared hit=3852
                                            ->  Bitmap Heap Scan on anuncios_raw a (actual rows=6626.00 loops=1)
                                                  Recheck Cond: (last_seen >= ((InitPlan 2).col1 - 30))
                                                  Heap Blocks: exact=3839
                                                  Buffers: shared hit=3852
                                                  ->  Bitmap Index Scan on ix_anuncios_raw_last_seen (actual rows=6730.00 loops=1)
                                                        Index Cond: (last_seen >= ((InitPlan 2).col1 - 30))
                                                        Index Searches: 1
                                                        Buffers: shared hit=13
```

**Después** (0,053 ms)

```
Bitmap Heap Scan on mv_precio_m2_zona (actual rows=31.00 loops=1)
  Recheck Cond: ((ciudad = 'Itagüí'::text) AND (operacion = 'venta'::text) AND (tipo = 'apartamento'::text))
  Heap Blocks: exact=5
  Buffers: shared hit=7
  ->  Bitmap Index Scan on ix_mv_precio_m2_zona_ciudad (actual rows=31.00 loops=1)
        Index Cond: ((ciudad = 'Itagüí'::text) AND (operacion = 'venta'::text) AND (tipo = 'apartamento'::text))
        Index Searches: 1
        Buffers: shared hit=2
```

</details>

<details>
<summary>Evolución mensual de un barrio (/zonas/{barrio}/evolucion)</summary>

**Antes** (2.760,109 ms)

```
Sort (actual rows=11.00 loops=1)
  Sort Key: (make_date((d.anio)::integer, (d.mes)::integer, 1))
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=7703 read=12870, temp read=10389 written=25928
  ->  GroupAggregate (actual rows=11.00 loops=1)
        Group Key: h.ubicacion_id, h.tipo_inmueble_id, (make_date((d.anio)::integer, (d.mes)::integer, 1))
        Buffers: shared hit=7703 read=12870, temp read=10389 written=25928
        ->  Sort (actual rows=2646.00 loops=1)
              Sort Key: h.ubicacion_id, h.tipo_inmueble_id, (make_date((d.anio)::integer, (d.mes)::integer, 1))
              Sort Method: quicksort  Memory: 283kB
              Buffers: shared hit=7703 read=12870, temp read=10389 written=25928
              ->  Nested Loop (actual rows=2646.00 loops=1)
                    Join Filter: (t.id = h.tipo_inmueble_id)
                    Rows Removed by Join Filter: 692
                    Buffers: shared hit=7703 read=12870, temp read=10389 written=25928
                    ->  Index Scan using dim_tipo_inmueble_pkey on dim_tipo_inmueble t (actual rows=1.00 loops=1)
                          Filter: (nombre = 'apartamento'::text)
                          Rows Removed by Filter: 3
                          Index Searches: 1
                          Buffers: shared hit=2
                    ->  Hash Join (actual rows=3338.00 loops=1)
                          Hash Cond: (h.ubicacion_id = u.id)
                          Buffers: shared hit=7701 read=12870, temp read=10389 written=25928
                          ->  HashAggregate (actual rows=149425.00 loops=1)
                                Group Key: h.ubicacion_id, h.tipo_inmueble_id, h.inmueble_id, d.anio, d.mes
                                Batches: 65  Memory Usage: 8209kB  Disk Usage: 126232kB
                                Buffers: shared hit=7698 read=12870, temp read=10389 written=25928
                                ->  Hash Join (actual rows=1599290.00 loops=1)
                                      Hash Cond: (h.fecha_id = d.id)
                                      Buffers: shared hit=7698 read=12870
                                      ->  Seq Scan on hecho_publicaciones h (actual rows=1599290.00 loops=1)
                                            Filter: (operacion = 'venta'::text)
                                            Buffers: shared hit=7686 read=12870
                                      ->  Hash (actual rows=1826.00 loops=1)
                                            Buckets: 2048  Batches: 1  Memory Usage: 88kB
                                            Buffers: shared hit=12
                                            ->  Seq Scan on dim_tiempo d (actual rows=1826.00 loops=1)
                                                  Buffers: shared hit=12
                          ->  Hash (actual rows=1.00 loops=1)
                                Buckets: 1024  Batches: 1  Memory Usage: 9kB
                                Buffers: shared hit=3
                                ->  Seq Scan on dim_ubicacion u (actual rows=1.00 loops=1)
                                      Filter: ((ciudad = 'Itagüí'::text) AND (barrio = 'Ditaires'::text))
                                      Rows Removed by Filter: 354
                                      Buffers: shared hit=3
Planning:
  Buffers: shared hit=3
```

**Después** (0,105 ms)

```
Sort (actual rows=11.00 loops=1)
  Sort Key: mes
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=3
  ->  Bitmap Heap Scan on mv_evolucion_mensual (actual rows=11.00 loops=1)
        Recheck Cond: ((ciudad = 'Itagüí'::text) AND (barrio = 'Ditaires'::text) AND (operacion = 'venta'::text) AND (tipo = 'apartamento'::text))
        Heap Blocks: exact=1
        Buffers: shared hit=3
        ->  Bitmap Index Scan on ix_mv_evolucion_mensual_barrio (actual rows=11.00 loops=1)
              Index Cond: ((ciudad = 'Itagüí'::text) AND (barrio = 'Ditaires'::text) AND (operacion = 'venta'::text) AND (tipo = 'apartamento'::text))
              Index Searches: 1
              Buffers: shared hit=2
```

</details>

<details>
<summary>Comparar 3 barrios (/comparar)</summary>

**Antes** (31,124 ms)

```
GroupAggregate (actual rows=1.00 loops=1)
  Group Key: v.ubicacion_id, u.barrio, v.tipo_inmueble_id
  Buffers: shared hit=10754
  ->  Sort (actual rows=132.00 loops=1)
        Sort Key: v.ubicacion_id, u.barrio, v.tipo_inmueble_id
        Sort Method: quicksort  Memory: 35kB
        Buffers: shared hit=10754
        ->  Nested Loop (actual rows=132.00 loops=1)
              Buffers: shared hit=10754
              ->  Nested Loop (actual rows=3450.00 loops=1)
                    Join Filter: (t.id = v.tipo_inmueble_id)
                    Rows Removed by Join Filter: 3160
                    Buffers: shared hit=3854
                    ->  Index Scan using dim_tipo_inmueble_pkey on dim_tipo_inmueble t (actual rows=1.00 loops=1)
                          Filter: (nombre = 'apartamento'::text)
                          Rows Removed by Filter: 3
                          Index Searches: 1
                          Buffers: shared hit=2
                    ->  Subquery Scan on v (actual rows=6610.00 loops=1)
                          Filter: (v.operacion = 'venta'::text)
                          Buffers: shared hit=3852
                          ->  Unique (actual rows=6610.00 loops=1)
                                Buffers: shared hit=3852
                                InitPlan 2
                                  ->  Result (actual rows=1.00 loops=1)
                                        Buffers: shared hit=3
                                        InitPlan 1
                                          ->  Limit (actual rows=1.00 loops=1)
                                                Buffers: shared hit=3
                                                ->  Index Only Scan Backward using ix_anuncios_raw_last_seen on anuncios_raw (actual rows=1.00 loops=1)
                                                      Heap Fetches: 0
                                                      Index Searches: 1
                                                      Buffers: shared hit=3
                                ->  Sort (actual rows=6626.00 loops=1)
                                      Sort Key: a.inmueble_id, a.last_seen DESC, a.scraped_at DESC
                                      Sort Method: quicksort  Memory: 607kB
                                      Buffers: shared hit=3852
                                      ->  Bitmap Heap Scan on anuncios_raw a (actual rows=6626.00 loops=1)
                                            Recheck Cond: (last_seen >= ((InitPlan 2).col1 - 30))
                                            Heap Blocks: exact=3839
                                            Buffers: shared hit=3852
                                            ->  Bitmap Index Scan on ix_anuncios_raw_last_seen (actual rows=6730.00 loops=1)
                                                  Index Cond: (last_seen >= ((InitPlan 2).col1 - 30))
                                                  Index Searches: 1
                                                  Buffers: shared hit=13
              ->  Index Scan using dim_ubicacion_pkey on dim_ubicacion u (actual rows=0.04 loops=3450)
                    Index Cond: (id = v.ubicacion_id)
                    Filter: ((ciudad = 'Itagüí'::text) AND (barrio = ANY ('{Ditaires,Prado,Lorena}'::text[])))
                    Rows Removed by Filter: 1
                    Index Searches: 3450
                    Buffers: shared hit=6900
```

**Después** (0,141 ms)

```
Index Scan using ix_mv_precio_m2_zona_ciudad on mv_precio_m2_zona (actual rows=1.00 loops=1)
  Index Cond: ((ciudad = 'Itagüí'::text) AND (operacion = 'venta'::text) AND (tipo = 'apartamento'::text) AND (barrio = ANY ('{Ditaires,Prado,Lorena}'::text[])))
  Index Searches: 1
  Buffers: shared hit=3
```

</details>
