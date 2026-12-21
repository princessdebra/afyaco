from app.services.chat_hub import ChatHub

# ChatHub is a generic UUID-keyed WebSocket room registry — nothing about it
# is actually specific to consultations, so a separate instance (own room
# namespace, never mixed with consultation_id keys) covers order-inquiry
# threads too without duplicating the connect/disconnect/broadcast logic.
hub = ChatHub()
