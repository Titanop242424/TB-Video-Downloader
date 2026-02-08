import asyncio
import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
import httpx
import aiohttp
import tempfile

BOT_TOKEN = "7828525928:AAEyxfC-kQU1s9tejGKsu4am0iSS8ifF8iI"
API_URL = "http://127.0.0.1:5000/process"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command handler"""
    welcome_text = """<b>🎬 Terabox Video Bot</b>

Send me a Terabox link and I'll:
1. 📥 Download the video
2. 🎬 Give you HTML player link
3. ⬇️ Send video file directly

<b>✨ Features:</b>
• Stream in HTML player
• Direct download option
• Auto-delete after 30 minutes

Send a Terabox link now!</b>"""
    
    await update.message.reply_text(
        welcome_text,
        parse_mode='HTML'
    )

async def edit_loading_message(message, text, step=None, total_steps=4):
    """Edit loading message with progress"""
    icons = ["🔍", "🔗", "⚙️", "✅"]
    
    if step is not None and step > 0 and step <= len(icons):
        icon = icons[step-1]
        progress_bar = "█" * step + "░" * (total_steps - step)
        text = f"{icon} <b>Step {step}/{total_steps}</b>\n{progress_bar}\n\n{text}"
    
    return await message.edit_text(text, parse_mode='HTML')

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle Terabox links"""
    url = update.message.text.strip()
    
    if not url.startswith(('http://', 'https://')):
        await update.message.reply_text("❌ <b>Please send a valid URL</b>", parse_mode='HTML')
        return
    
    # Show initial loading message with better font
    message = await update.message.reply_text(
        "⏳ <b>Processing Started</b>\n"
        "░░░░ (0/4)\n\n"
        "<i>Please wait while I process your request...</i>",
        parse_mode='HTML'
    )
    
    try:
        # Step 1: Validating URL
        await edit_loading_message(
            message,
            "<i>Validating Terabox URL...</i>",
            step=1
        )
        
        # Step 2: Getting download link
        await edit_loading_message(
            message,
            "<i>Getting download link from Terabox...</i>",
            step=2
        )
        
        # Call API with timeout
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                API_URL,
                json={"url": url, "ttl": 1800},
                headers={"Content-Type": "application/json"}
            )
            
            if response.status_code != 200:
                await edit_loading_message(
                    message,
                    f"❌ <b>API Error:</b> Status {response.status_code}",
                    step=4
                )
                return
            
            data = response.json()
            
            if data.get("status") != "success":
                error_msg = data.get("message", "Unknown error")
                await edit_loading_message(
                    message,
                    f"❌ <b>Error:</b> {error_msg}",
                    step=4
                )
                return
            
            # Get URLs from response
            player_url = data["player_url"]
            stream_url = data["stream_url"]
            file_id = data["file_id"]
            file_size = data.get("size", 0)
            
            # Step 3: Processing video
            await edit_loading_message(
                message,
                "<i>Preparing video options...</i>",
                step=3
            )
            
            # Step 4: Final message
            await edit_loading_message(
                message,
                f"✅ <b>Video Ready!</b>\n\n"
                f"📊 <b>Size:</b> <code>{file_size / (1024*1024):.1f} MB</code>\n"
                f"⏱️ <b>Valid for:</b> 30 minutes\n\n"
                f"<i>Choose how you want to access the video:</i>",
                step=4
            )
            
            # Create buttons
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("🎬 Watch in Browser", url=player_url)
            ], [
                InlineKeyboardButton("⬇️ Download to Telegram", callback_data=f"download_{file_id}")
            ]])
            
            # Edit final message with buttons
            await message.edit_text(
                f"<b>🎬 Video Ready!</b>\n\n"
                f"📊 <b>Size:</b> <code>{file_size / (1024*1024):.1f} MB</code>\n"
                f"⏱️ <b>Valid for:</b> 30 minutes\n\n"
                f"<b>Choose an option:</b>\n"
                f"• <b>🎬 Watch in Browser</b> - Open in HTML player\n"
                f"• <b>⬇️ Download to Telegram</b> - Get video file\n\n"
                f"<i>The video will auto-delete after 30 minutes</i>",
                reply_markup=keyboard,
                parse_mode='HTML'
            )
            
            # Store data for callback
            context.user_data[file_id] = {
                'stream_url': stream_url,
                'player_url': player_url,
                'size': file_size,
                'message_id': message.message_id,
                'chat_id': update.message.chat_id
            }
    
    except httpx.TimeoutException:
        await edit_loading_message(
            message,
            "⏱️ <b>Timeout Error</b>\n\n"
            "<i>The request took too long. Terabox might be slow.\n"
            "Please try again later.</i>",
            step=4
        )
    except Exception as e:
        await edit_loading_message(
            message,
            f"❌ <b>Error</b>\n\n"
            f"<i>Something went wrong:</i>\n<code>{str(e)[:100]}</code>",
            step=4
        )

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle button callbacks - Simplified version"""
    query = update.callback_query
    await query.answer()
    
    data = query.data
    
    if data.startswith("download_"):
        file_id = data.replace("download_", "")
        file_info = context.user_data.get(file_id)
        
        if not file_info:
            await query.message.reply_text("❌ Session expired. Send link again.")
            return
        
        # Delete original message immediately
        try:
            await context.bot.delete_message(
                chat_id=query.message.chat_id,
                message_id=query.message.message_id
            )
        except:
            pass
        
        # Send "processing" message
        processing_msg = await query.message.reply_text("📤 Sending video...")
        
        try:
            # Try to send video directly from URL
            video_url = file_info['stream_url']
            
            # Download and send in one go
            async with aiohttp.ClientSession() as session:
                async with session.get(video_url) as resp:
                    if resp.status == 200:
                        # Read video data
                        video_data = await resp.read()
                        
                        # Send to Telegram
                        await query.message.reply_video(
                            video=video_data,
                            caption=f"✅ Video Downloaded!\n\n"
                                   f"📊 Size: {len(video_data)/(1024*1024):.1f} MB\n"
                                   f"⏱️ Valid for: 30 minutes",
                            supports_streaming=True
                        )
                        
                        # Delete processing message
                        await processing_msg.delete()
                        
                        # Send browser option
                        watch_keyboard = InlineKeyboardMarkup([
                            [InlineKeyboardButton("🎬 Watch in Browser", url=file_info['player_url'])]
                        ])
                        
                        await query.message.reply_text(
                            "🎬 Want to watch in browser with better controls?",
                            reply_markup=watch_keyboard
                        )
                        
                    else:
                        await processing_msg.edit_text(f"❌ Server error: {resp.status}")
                        
        except Exception as e:
            await processing_msg.edit_text(f"❌ Error: {str(e)[:100]}")
            
            # Still offer browser option
            watch_keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("🎬 Watch in Browser", url=file_info['player_url'])]
            ])
            
            await query.message.reply_text(
                "Try watching in browser instead:",
                reply_markup=watch_keyboard
            )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Help command with better formatting"""
    help_text = """<b>📖 How to use this bot:</b>

1. <b>Copy</b> any Terabox video link
2. <b>Send</b> it to this bot
3. <b>Wait</b> for processing (5-30 seconds)
4. <b>Choose</b> from options:
   • 🎬 <b>Watch in browser</b> - HTML player
   • ⬇️ <b>Download to Telegram</b> - Get video file

<b>✨ Features:</b>
• High-quality video streaming
• Direct Telegram download
• Mobile-friendly player
• Auto cleanup (30 minutes)

<b>⚠️ Note:</b> Videos auto-delete after 30 minutes for privacy.""" 
    
    await update.message.reply_text(help_text, parse_mode='HTML')

async def unknown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle unknown commands"""
    await update.message.reply_text("<b>Send me a Terabox link to get started!</b>", parse_mode='HTML')

def main():
    """Start the bot"""
    # Create application
    application = ApplicationBuilder().token(BOT_TOKEN).build()
    
    # Add handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Add callback query handler for buttons
    from telegram.ext import CallbackQueryHandler
    application.add_handler(CallbackQueryHandler(button_callback))
    
    application.add_handler(MessageHandler(filters.COMMAND, unknown))
    
    print("🤖 Telegram Bot is starting...")
    print(f"🌐 API Server: {API_URL}")
    print("✅ Ready to process Terabox links!")
    print("✨ Using HTML formatting for better fonts")
    
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
