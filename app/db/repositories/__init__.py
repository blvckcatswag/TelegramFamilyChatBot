"""Compatibility imports for existing callers. New code imports individual modules."""
from .chats import (
    get_or_create_chat as get_or_create_chat,
    set_chat_active as set_chat_active,
    set_chat_banned as set_chat_banned,
    is_chat_banned as is_chat_banned,
    get_all_active_chats as get_all_active_chats,
    get_chat_count as get_chat_count,
    migrate_chat as migrate_chat,
)
from .users import (
    get_or_create_user as get_or_create_user,
    get_user_by_username as get_user_by_username,
    get_user_role as get_user_role,
    set_user_role as set_user_role,
    assign_owner as assign_owner,
    get_user_count as get_user_count,
)
from .settings import (
    get_settings as get_settings,
    update_setting as update_setting,
)
from .weather import (
    add_weather_city as add_weather_city,
    remove_weather_city as remove_weather_city,
    get_weather_cities as get_weather_cities,
)
from .reminders import (
    create_reminder as create_reminder,
    get_active_reminders as get_active_reminders,
    get_all_active_reminders as get_all_active_reminders,
    deactivate_reminder as deactivate_reminder,
    delete_reminder as delete_reminder,
)
from .birthdays import (
    add_birthday as add_birthday,
    get_birthdays as get_birthdays,
    get_all_birthdays as get_all_birthdays,
    update_birthday_notified as update_birthday_notified,
    delete_birthday as delete_birthday,
)
from .cactus import (
    get_cactus as get_cactus,
    update_cactus as update_cactus,
    reset_cactus as reset_cactus,
    get_cactus_top as get_cactus_top,
)
from .cat import (
    get_cat as get_cat,
    update_cat as update_cat,
    decay_cat_affinity as decay_cat_affinity,
    get_cat_top as get_cat_top,
)
from .home import (
    get_home_order as get_home_order,
    update_home_order as update_home_order,
    get_home_actions_today as get_home_actions_today,
    add_home_action as add_home_action,
    decay_home_orders as decay_home_orders,
    reset_home_orders as reset_home_orders,
)
from .duels import (
    create_duel as create_duel,
    get_last_duel_time as get_last_duel_time,
    get_duel_stats as get_duel_stats,
    get_duel_top as get_duel_top,
)
from .roulette import (
    create_roulette as create_roulette,
    get_roulette_survival_count as get_roulette_survival_count,
    create_active_roulette as create_active_roulette,
    get_active_roulette as get_active_roulette,
    get_all_active_roulettes as get_all_active_roulettes,
    update_active_roulette as update_active_roulette,
    delete_active_roulette as delete_active_roulette,
    get_last_roulette_time as get_last_roulette_time,
)
from .quotes import (
    save_quote as save_quote,
    get_random_quote as get_random_quote,
    get_last_quotes as get_last_quotes,
    get_message_data as get_message_data,
    get_quote_count_by_category as get_quote_count_by_category,
    get_quote_counts as get_quote_counts,
)
from .translator import (
    log_translator as log_translator,
    get_translator_top as get_translator_top,
)
from .mutes import (
    log_mute as log_mute,
    is_user_muted as is_user_muted,
    get_active_mute_until as get_active_mute_until,
)
from .messages import (
    save_message_author as save_message_author,
    get_message_author as get_message_author,
    cleanup_old_message_authors as cleanup_old_message_authors,
)
from .reactions import (
    save_reaction as save_reaction,
    get_top_reactions as get_top_reactions,
    get_my_reactions_count as get_my_reactions_count,
    get_reactions_received_top as get_reactions_received_top,
    get_clown_reactions_top as get_clown_reactions_top,
)
from .awards import (
    save_award as save_award,
    get_awards as get_awards,
    get_all_awards as get_all_awards,
)
from .feedback import (
    create_feedback as create_feedback,
    get_open_feedback as get_open_feedback,
    count_open_feedback as count_open_feedback,
    close_feedback as close_feedback,
    get_feedback_by_id as get_feedback_by_id,
    get_all_feedback as get_all_feedback,
)
from .blackjack import (
    get_blackjack_profile as get_blackjack_profile,
    update_blackjack_balance as update_blackjack_balance,
    claim_weekly_credits as claim_weekly_credits,
    get_blackjack_top as get_blackjack_top,
    get_blackjack_lenders as get_blackjack_lenders,
    transfer_blackjack_credits as transfer_blackjack_credits,
)
