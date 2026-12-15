INSERT INTO compliance.merchants (id, merchant_code, name, risk_tier, daily_limit_minor, max_velocity_per_minute, settlement_sla, created_at, updated_at)
VALUES
    ('22222222-2222-2222-2222-222222222201', 'zomato', 'Zomato Hyperpure Pvt Ltd', 'LOW', 50000000, 30, 'Tp+1', NOW(), NOW()),
    ('22222222-2222-2222-2222-222222222202', 'swiggy', 'Swiggy Bundl Technologies', 'MEDIUM', 10000000, 15, 'Tp+1', NOW(), NOW()),
    ('22222222-2222-2222-2222-222222222203', 'flipkart-intl', 'Flipkart CrossBorder Remit', 'HIGH', 5000000, 5, 'Tp+0', NOW(), NOW())
ON CONFLICT (merchant_code) DO NOTHING;
