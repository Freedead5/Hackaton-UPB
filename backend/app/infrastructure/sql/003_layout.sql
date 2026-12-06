INSERT INTO racks(code,label)
SELECT 'R'||r,'Rack '||r FROM generate_series(1,4) r ON CONFLICT DO NOTHING;
INSERT INTO rack_levels
SELECT 'R'||r,n FROM generate_series(1,4) r CROSS JOIN generate_series(1,3) n
ON CONFLICT DO NOTHING;

WITH shelf(level, quantity, size, w, h, d, weight, clearance) AS (
    VALUES (3,6,'pequeno',40,40,60,10,2), (2,4,'mediano',60,45,60,20,2),
           (1,2,'grande',120,50,60,45,2)
)
INSERT INTO slots (code,kind,rack_code,level,width,height,depth,weight,accepts_fragile,
    size,nominal_width,nominal_height,nominal_depth,opening_width,opening_height,
    layout_row,layout_column,relative_width,x,y)
SELECT 'R'||r||'-N'||level||'-'||chr(64+c),'rack','R'||r,level,
    w-clearance,h-clearance,d-clearance,weight,level=2,size,w,h,d,w-clearance,h-clearance,
    4-level,c,w::numeric/40,(c-1)*w,CASE level WHEN 3 THEN 0 WHEN 2 THEN 40 ELSE 85 END
FROM generate_series(1,4) r CROSS JOIN shelf CROSS JOIN LATERAL generate_series(1,quantity) c
ON CONFLICT (code) DO UPDATE SET
    width=excluded.width,height=excluded.height,depth=excluded.depth,weight=excluded.weight,
    accepts_fragile=excluded.accepts_fragile,size=excluded.size,nominal_width=excluded.nominal_width,
    nominal_height=excluded.nominal_height,nominal_depth=excluded.nominal_depth,
    opening_width=excluded.opening_width,opening_height=excluded.opening_height,
    layout_row=excluded.layout_row,layout_column=excluded.layout_column,
    relative_width=excluded.relative_width,x=excluded.x,y=excluded.y;

WITH boxes AS (
    SELECT i, CASE WHEN i<=12 THEN 'pequeno' WHEN i<=20 THEN 'mediano' ELSE 'grande' END AS size,
        CASE WHEN i<=12 THEN 40 WHEN i<=20 THEN 50 ELSE 80 END AS w,
        CASE WHEN i<=12 THEN 30 ELSE 45 END AS h,
        CASE WHEN i<=12 THEN 50 ELSE 55 END AS d,
        CASE WHEN i<=12 THEN 8 WHEN i<=20 THEN 18 ELSE 30 END AS weight,
        CASE WHEN i<=12 THEN 1 ELSE 2 END AS row
    FROM generate_series(1,24) i
)
INSERT INTO slots (code,kind,module_code,width,height,depth,weight,accepts_fragile,
    size,nominal_width,nominal_height,nominal_depth,opening_width,opening_height,
    layout_row,layout_column,relative_width,relative_height,x,y)
SELECT 'C-'||lpad(i::text,2,'0'),'casillero','QR-BIMODAL',w,h,d,weight,false,size,w,h,d,w,h,
    row,(i-1)%12+1,w::numeric/40,h::numeric/30,
    COALESCE(SUM(w) OVER (PARTITION BY row ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING),0),
    CASE row WHEN 1 THEN 0 ELSE 30 END
FROM boxes
ON CONFLICT (code) DO UPDATE SET
    module_code=excluded.module_code,width=excluded.width,height=excluded.height,depth=excluded.depth,
    weight=excluded.weight,size=excluded.size,nominal_width=excluded.nominal_width,
    nominal_height=excluded.nominal_height,nominal_depth=excluded.nominal_depth,
    opening_width=excluded.opening_width,opening_height=excluded.opening_height,
    layout_row=excluded.layout_row,layout_column=excluded.layout_column,
    relative_width=excluded.relative_width,relative_height=excluded.relative_height,x=excluded.x,y=excluded.y;
INSERT INTO locker_state (slot_code,parcel_present)
SELECT s.code, EXISTS (SELECT 1 FROM parcels p WHERE p.slot_code=s.code AND p.status='disponible')
FROM slots s WHERE s.kind='casillero' ON CONFLICT DO NOTHING;
ALTER TABLE slots ADD CONSTRAINT storage_level_fk FOREIGN KEY (rack_code,level) REFERENCES rack_levels;
