CREATE VIEW [dbo].[vw_AdeliePenguins] AS
SELECT
    [studyName],
    [Sample_Number],
    [Species],
    [Region],
    [Island],
    [Stage],
    [Individual_ID],
    [Clutch_Completion],
    [Date_Egg],
    [Culmen_Length_mm],
    [Culmen_Depth_mm],
    [Flipper_Length_mm],
    [Body_Mass_g],
    [Sex],
    [Delta_15_N_o_oo],
    [Delta_13_C_o_oo],
    [Comments]
FROM [dbo].[Penguins]
WHERE [Species] LIKE '%Adelie%';

GO

