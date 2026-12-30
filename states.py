from aiogram.fsm.state import State, StatesGroup


class TaskCreationStates(StatesGroup):
    choosing_platform = State()
    entering_custom_platform = State()
    entering_payment = State()
    entering_quantity = State()
    entering_description = State()
    preview = State()
    scheduling_custom_time = State()


class TaskEditStates(StatesGroup):
    choosing_field = State()
    editing_value = State()


class OwnerStates(StatesGroup):
    adding_admin = State()
    extending_admin_days = State()
    setting_channel = State()
    adding_platform = State()
    editing_template = State()
    editing_footer = State()
    editing_post_interval = State()
    editing_auto_close = State()
