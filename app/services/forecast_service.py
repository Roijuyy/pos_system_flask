from datetime import datetime, timedelta
from extensions import db
from app.models import Order, OrderItem, MenuItem, Ingredient
from app.services.inventory_service import get_active_recipe_version

def generate_demand_forecast(branch_id: int, target_date: datetime.date, weeks_back: int = 4) -> dict:
    """Estimates future menu item and ingredient demand using historical sales averages.
    
    Averages are calculated by matching weekdays and grouping by shift time period:
      - morning: 00:00 - 11:59
      - afternoon: 12:00 - 17:59
      - night: 18:00 - 23:59
    """
    target_weekday = target_date.weekday()  # 0 = Monday, ..., 6 = Sunday
    today = datetime.utcnow().date()
    
    # Range of historical weeks back from today
    start_dt = datetime(today.year, today.month, today.day) - timedelta(weeks=weeks_back)
    end_dt = datetime(today.year, today.month, today.day)
    
    # Calculate occurrences of target_weekday in [start_dt, end_dt)
    occurrences = 0
    curr = start_dt.date()
    while curr < today:
        if curr.weekday() == target_weekday:
            occurrences += 1
        curr += timedelta(days=1)
        
    if occurrences == 0:
        occurrences = 1
        
    # Query sales matching the branch and time window
    query = db.session.query(
        Order.opened_at,
        OrderItem.item_id,
        MenuItem.name.label('item_name'),
        OrderItem.quantity
    ).join(OrderItem, Order.order_id == OrderItem.order_id)\
     .join(MenuItem, OrderItem.item_id == MenuItem.item_id)\
     .filter(
         Order.status == 'paid',
         OrderItem.status != 'cancelled',
         Order.opened_at >= start_dt,
         Order.opened_at < end_dt
     )
     
    if branch_id is not None:
        query = query.filter(Order.branch_id == branch_id)
        
    sales_data = query.all()
    
    # Aggregate sales by menu item and shift
    item_forecasts = {}
    for opened_at, item_id, item_name, quantity in sales_data:
        if opened_at.weekday() != target_weekday:
            continue
            
        if item_id not in item_forecasts:
            item_forecasts[item_id] = {
                "item_id": item_id,
                "item_name": item_name,
                "shifts": {"morning": 0.0, "afternoon": 0.0, "night": 0.0},
                "daily_total": 0.0
            }
            
        # Determine shift
        hour = opened_at.hour
        if 0 <= hour < 12:
            shift = 'morning'
        elif 12 <= hour < 18:
            shift = 'afternoon'
        else:
            shift = 'night'
            
        qty = float(quantity)
        item_forecasts[item_id]["shifts"][shift] += qty
        item_forecasts[item_id]["daily_total"] += qty
        
    # Compute average forecasts
    forecast_results = []
    for item_id, data in item_forecasts.items():
        data["shifts"]["morning"] = round(data["shifts"]["morning"] / occurrences, 2)
        data["shifts"]["afternoon"] = round(data["shifts"]["afternoon"] / occurrences, 2)
        data["shifts"]["night"] = round(data["shifts"]["night"] / occurrences, 2)
        data["daily_total"] = round(data["daily_total"] / occurrences, 2)
        forecast_results.append(data)
        
    # Sort items by forecasted daily total descending
    forecast_results.sort(key=lambda x: x["daily_total"], reverse=True)
    
    # Aggregate ingredient forecasts using recipe versions active at noon on the target date
    ingredient_forecasts = {}
    target_dt = datetime(target_date.year, target_date.month, target_date.day, 12, 0)
    
    for item_id, data in item_forecasts.items():
        item_qty = data["daily_total"]  # uses the averaged daily total
        if item_qty <= 0:
            continue
            
        version = get_active_recipe_version(item_id, target_dt)
        if version:
            for ii in version.ingredients:
                ing_id = ii.ingredient_id
                ing_name = ii.ingredient.name
                ing_unit = ii.ingredient.unit
                ing_qty_in_stock = float(ii.ingredient.qty_in_stock or 0)
                qty_needed = float(ii.qty_used) * item_qty
                
                if ing_id not in ingredient_forecasts:
                    ingredient_forecasts[ing_id] = {
                        "ingredient_id": ing_id,
                        "ingredient_name": ing_name,
                        "unit": ing_unit,
                        "qty_in_stock": ing_qty_in_stock,
                        "qty_demanded": 0.0
                    }
                ingredient_forecasts[ing_id]["qty_demanded"] += qty_needed
                
    # Sort ingredients by demand descending
    ingredient_results = list(ingredient_forecasts.values())
    for data in ingredient_results:
        data["qty_demanded"] = round(data["qty_demanded"], 4)
        # Suggest safety status (warning if stock is lower than forecasted demand)
        data["shortage"] = max(0.0, round(data["qty_demanded"] - data["qty_in_stock"], 4))
        
    ingredient_results.sort(key=lambda x: x["qty_demanded"], reverse=True)
    
    # Generate intelligent suggestions
    suggestions = []
    
    # 1. Stock Shortage Suggestions (Critical alert)
    shortages = [ing for ing in ingredient_results if ing["shortage"] > 0]
    for ing in shortages:
        suggestions.append({
            "type": "danger",
            "category": "Stock Shortage",
            "icon": "fa-solid fa-triangle-exclamation text-danger",
            "message": f"Critical shortage of {ing['ingredient_name']}. Forecasted demand is {ing['qty_demanded']:.2f} {ing['unit']}, but you only have {ing['qty_in_stock']:.2f} {ing['unit']} in stock.",
            "action": f"Initiate a Purchase Order for at least {ing['shortage']:.2f} {ing['unit']} of {ing['ingredient_name']} immediately."
        })

    # 2. Prep suggestions for high demand items
    high_demand_items = [item for item in forecast_results if item["daily_total"] > 5]
    for item in high_demand_items[:3]: # top 3 high demand items
        suggestions.append({
            "type": "warning",
            "category": "Prep Recommendation",
            "icon": "fa-solid fa-kitchen-set text-warning",
            "message": f"High demand expected for {item['name']} ({item['daily_total']:.1f} avg servings forecasted).",
            "action": f"Prep ingredients and prepare kitchen stations for {item['name']} before shift rushes."
        })

    # 3. Staffing Suggestions based on shifts
    shift_totals = {"morning": 0.0, "afternoon": 0.0, "night": 0.0}
    for item in forecast_results:
        for s in shift_totals:
            shift_totals[s] += item["shifts"].get(s, 0.0)

    if sum(shift_totals.values()) > 0:
        peak_shift = max(shift_totals, key=shift_totals.get)
        peak_qty = shift_totals[peak_shift]
        suggestions.append({
            "type": "info",
            "category": "Staffing Advice",
            "icon": "fa-solid fa-users-gear text-info",
            "message": f"Peak sales volume is forecasted during the {peak_shift.title()} shift ({peak_qty:.1f} avg items).",
            "action": f"Optimize staffing schedules and assign extra personnel to the {peak_shift.title()} shift."
        })

    if not shortages:
        suggestions.append({
            "type": "success",
            "category": "Inventory Status",
            "icon": "fa-solid fa-circle-check text-success",
            "message": "All forecasted ingredient requirements are fully covered by your current stock levels.",
            "action": "Maintain normal procurement cycle. No immediate stock issues detected."
        })
        
    return {
        "target_date": target_date.strftime('%Y-%m-%d'),
        "target_weekday": target_date.strftime('%A'),
        "weeks_back": weeks_back,
        "occurrences": occurrences,
        "item_forecasts": forecast_results,
        "ingredient_forecasts": ingredient_results,
        "suggestions": suggestions
    }
