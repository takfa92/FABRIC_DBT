with

orders as (

    select * from {{ ref('stg_orders') }}

),

order_items as (

    select * from {{ ref('order_items') }}

),

order_items_summary as (

    select
        order_id,

        sum(supply_cost) as order_cost,
        sum(product_price) as order_items_subtotal,
        count(order_item_id) as count_order_items,
        
        -- Try switching these from 'sum' to 'count' and then run 'dbt test'
        sum(
            case
                when is_food_item = 1 then 1
                else 0
            end
        ) as count_food_items,
        sum(
            case
                when is_drink_item = 1 then 1
                else 0
            end
        ) as count_drink_items

    from order_items

    group by order_id

),

compute_booleans as (

    select
        orders.*,

        order_items_summary.order_cost,
        order_items_summary.order_items_subtotal,
        order_items_summary.count_food_items,
        order_items_summary.count_drink_items,
        order_items_summary.count_order_items,
        case
            when order_items_summary.count_food_items > 0 then cast(1 as bit)
            else cast(0 as bit)
        end as is_food_order,
        case
            when order_items_summary.count_drink_items > 0 then cast(1 as bit)
            else cast(0 as bit)
        end as is_drink_order

    from orders

    left join
        order_items_summary
        on orders.order_id = order_items_summary.order_id

),

customer_order_count as (

    select
        *,

        row_number() over (
            partition by customer_id
            order by order_date asc
        ) as customer_order_number

    from compute_booleans

)

select * from customer_order_count
