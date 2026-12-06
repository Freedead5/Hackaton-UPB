INSERT INTO racks (code, label) VALUES ('R1', 'Rack 1'), ('R2', 'Rack 2')
ON CONFLICT (code) DO NOTHING;

INSERT INTO slots (code, kind, rack_code, level, width, height, depth, weight, accepts_fragile)
VALUES
    ('R1-N1-A', 'rack', 'R1', 1, 110, 40, 55, 45, false),
    ('R1-N2-A', 'rack', 'R1', 2, 110, 40, 55, 20, true),
    ('R1-N3-A', 'rack', 'R1', 3, 110, 40, 55, 10, false),
    ('R2-N1-A', 'rack', 'R2', 1, 110, 40, 55, 45, false),
    ('R2-N2-A', 'rack', 'R2', 2, 110, 40, 55, 20, true),
    ('R2-N3-A', 'rack', 'R2', 3, 110, 40, 55, 10, false),
    ('C-01', 'casillero', NULL, NULL, 40, 30, 50, 10, false),
    ('C-02', 'casillero', NULL, NULL, 40, 30, 50, 10, false),
    ('C-03', 'casillero', NULL, NULL, 50, 45, 55, 20, false),
    ('C-04', 'casillero', NULL, NULL, 50, 45, 55, 20, false)
ON CONFLICT (code) DO NOTHING;
