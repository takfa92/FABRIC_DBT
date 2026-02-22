CREATE TABLE [dbo].[Penguins] (
    [studyName]         NVARCHAR (50)  NOT NULL,
    [Sample_Number]     NVARCHAR (100) NOT NULL,
    [Species]           NVARCHAR (50)  NOT NULL,
    [Region]            NVARCHAR (50)  NOT NULL,
    [Island]            NVARCHAR (50)  NOT NULL,
    [Stage]             NVARCHAR (50)  NOT NULL,
    [Individual_ID]     NVARCHAR (50)  NOT NULL,
    [Clutch_Completion] NVARCHAR (100) NOT NULL,
    [Date_Egg]          NVARCHAR (100) NOT NULL,
    [Culmen_Length_mm]  NVARCHAR (100) NULL,
    [Culmen_Depth_mm]   NVARCHAR (100) NULL,
    [Flipper_Length_mm] NVARCHAR (100) NULL,
    [Body_Mass_g]       NVARCHAR (100) NULL,
    [Sex]               NVARCHAR (50)  NULL,
    [Delta_15_N_o_oo]   NVARCHAR (100) NULL,
    [Delta_13_C_o_oo]   NVARCHAR (100) NULL,
    [Comments]          NVARCHAR (100) NULL
);


GO

