CREATE   VIEW [dbo].[vw_AdeliePenguins] AS
SELECT * FROM dbo.Penguins 
WHERE Species not like '%Adelie%'

GO

