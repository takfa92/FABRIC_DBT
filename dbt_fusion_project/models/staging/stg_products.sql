with

source as (

    -- {# This references seed (CSV) data - try switching to {{ source('ecom', 'raw_products') }} #}
    select * from {{ ref('raw_products') }}

),

renamed as (

    select

        ----------  ids
        sku as product_id,

        ---------- text
        name as product_name,
        type as product_type,
        description as product_description,


        ---------- numerics
        {{ cents_to_dollars('price') }} as product_price,

        ---------- booleans (SQL Server has no native boolean expression columns)
        case when type = 'jaffle' then cast(1 as bit) else cast(0 as bit) end as is_food_item,

        case when type = 'beverage' then cast(1 as bit) else cast(0 as bit) end as is_drink_item

    from source

)

select * from renamed
