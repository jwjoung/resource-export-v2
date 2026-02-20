"""
Slack Event Handler Lambda

Slack에서 오는 이벤트를 수신하고 처리합니다.
- URL Verification 처리
- Slash Command 처리
- Interactive Component (버튼, 모달 등) 처리
- App Home 이벤트 처리
- External Select 옵션 제공
- Resource Processor Lambda 비동기 호출
"""

import json
import os
import sys
import logging
import boto3
import hmac
import hashlib
import time
from urllib.parse import parse_qs

# shared 모듈 경로 추가
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from shared.config import settings
from shared.fitcloud_client import fitcloud_client
from shared.ui_builder import UIBuilder
from shared.slack_client import SlackClient

# 로깅 설정
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Lambda 클라이언트
lambda_client = boto3.client('lambda')

# Slack 클라이언트
slack_client = SlackClient(settings.SLACK_BOT_TOKEN)

# 환경 변수
SLACK_SIGNING_SECRET = settings.SLACK_SIGNING_SECRET
PROCESSOR_LAMBDA_NAME = settings.PROCESSOR_LAMBDA_NAME

# 캐시된 옵션 그룹 (Lambda warm start 활용)
_cached_option_groups = None
_cache_timestamp = 0
CACHE_TTL = 300  # 5분


def get_option_groups() -> list[dict]:
    """옵션 그룹을 가져옵니다 (캐시 사용)."""
    global _cached_option_groups, _cache_timestamp
    
    current_time = time.time()
    if _cached_option_groups and (current_time - _cache_timestamp) < CACHE_TTL:
        return _cached_option_groups
    
    try:
        _cached_option_groups = fitcloud_client.get_accounts_as_option_groups()
        _cache_timestamp = current_time
        return _cached_option_groups
    except Exception as e:
        logger.error(f"Failed to get option groups: {str(e)}")
        return []


def verify_slack_signature(event: dict) -> bool:
    """Slack 요청의 서명을 검증합니다."""
    if not SLACK_SIGNING_SECRET:
        logger.warning("SLACK_SIGNING_SECRET not set, skipping verification")
        return True
    
    headers = event.get('headers', {})
    
    # 헤더 키를 소문자로 정규화
    headers_lower = {k.lower(): v for k, v in headers.items()}
    
    timestamp = headers_lower.get('x-slack-request-timestamp', '')
    signature = headers_lower.get('x-slack-signature', '')
    body = event.get('body', '')
    
    if not timestamp or not signature:
        logger.warning("Missing timestamp or signature headers")
        return False
    
    # 5분 이상 된 요청 거부 (replay attack 방지)
    try:
        if abs(time.time() - int(timestamp)) > 60 * 5:
            logger.warning("Request timestamp is too old")
            return False
    except ValueError:
        logger.warning("Invalid timestamp format")
        return False
    
    # 서명 계산
    sig_basestring = f"v0:{timestamp}:{body}"
    my_signature = 'v0=' + hmac.new(
        SLACK_SIGNING_SECRET.encode(),
        sig_basestring.encode(),
        hashlib.sha256
    ).hexdigest()
    
    return hmac.compare_digest(my_signature, signature)


def invoke_processor(payload: dict) -> dict:
    """Resource Processor Lambda를 비동기로 호출합니다."""
    if not PROCESSOR_LAMBDA_NAME:
        logger.warning("PROCESSOR_LAMBDA_NAME not set")
        return {'success': False, 'error': 'Processor Lambda not configured'}
    
    try:
        response = lambda_client.invoke(
            FunctionName=PROCESSOR_LAMBDA_NAME,
            InvocationType='Event',  # 비동기 호출
            Payload=json.dumps(payload)
        )
        logger.info(f"Processor Lambda invoked: {response['StatusCode']}")
        return {'success': True, 'status_code': response['StatusCode']}
    except Exception as e:
        logger.error(f"Failed to invoke processor: {str(e)}")
        return {'success': False, 'error': str(e)}


def handle_url_verification(body: dict) -> dict:
    """Slack URL Verification Challenge를 처리합니다."""
    return {
        'statusCode': 200,
        'headers': {'Content-Type': 'text/plain'},
        'body': body.get('challenge', '')
    }


def handle_slash_command(body: dict) -> dict:
    """Slash Command를 처리합니다 - 모달을 엽니다."""
    command = body.get('command', [''])[0]
    text = body.get('text', [''])[0]
    user_id = body.get('user_id', [''])[0]
    trigger_id = body.get('trigger_id', [''])[0]
    
    logger.info(f"Slash command received: {command} {text} from {user_id}")
    
    try:
        # 옵션 그룹 가져오기
        option_groups = get_option_groups()
        
        # 모달 열기
        modal_view = UIBuilder.build_export_modal(option_groups)
        result = slack_client.open_modal(trigger_id, modal_view)
        
        if not result.get('ok'):
            logger.error(f"Failed to open modal: {result.get('error')}")
            return {
                'statusCode': 200,
                'headers': {'Content-Type': 'application/json'},
                'body': json.dumps({
                    'response_type': 'ephemeral',
                    'text': f"❌ 모달을 열 수 없습니다: {result.get('error')}"
                })
            }
        
        # 빈 응답 (모달이 열렸으므로)
        return {
            'statusCode': 200,
            'body': ''
        }
        
    except Exception as e:
        logger.error(f"Error handling slash command: {str(e)}")
        return {
            'statusCode': 200,
            'headers': {'Content-Type': 'application/json'},
            'body': json.dumps({
                'response_type': 'ephemeral',
                'text': f"❌ 오류가 발생했습니다: {str(e)}"
            })
        }


def handle_app_home_opened(event: dict) -> dict:
    """App Home 열림 이벤트를 처리합니다."""
    user_id = event.get('user', '')
    
    logger.info(f"App Home opened by {user_id}")
    
    try:
        # 옵션 그룹 가져오기
        option_groups = get_option_groups()
        
        # App Home 뷰 생성 (옵션 그룹 포함)
        home_view = UIBuilder.build_app_home_view(option_groups)
        
        # App Home 업데이트
        result = slack_client._request('views.publish', {
            'user_id': user_id,
            'view': home_view
        })
        
        if not result.get('ok'):
            logger.error(f"Failed to publish home view: {result.get('error')}")
        
    except Exception as e:
        logger.error(f"Error handling app home: {str(e)}")
        # 에러 시 시작 버튼만 있는 간단한 뷰 표시
        simple_view = UIBuilder.build_app_home_view(None)
        slack_client._request('views.publish', {
            'user_id': user_id,
            'view': simple_view
        })
    
    return {
        'statusCode': 200,
        'body': ''
    }


def handle_block_suggestion(payload: dict) -> dict:
    """External Select의 옵션 요청을 처리합니다."""
    action_id = payload.get('action_id', '')
    value = payload.get('value', '')  # 검색 쿼리
    
    logger.info(f"Block suggestion for {action_id}, query: {value}")
    
    if action_id == UIBuilder.ACTION_ACCOUNT_SELECT:
        option_groups = get_option_groups()
        options_response = UIBuilder.build_external_select_options(option_groups, value)
        
        return {
            'statusCode': 200,
            'headers': {'Content-Type': 'application/json'},
            'body': json.dumps(options_response)
        }
    
    return {
        'statusCode': 200,
        'headers': {'Content-Type': 'application/json'},
        'body': json.dumps({'options': []})
    }


def handle_view_submission(payload: dict) -> dict:
    """모달 제출을 처리합니다."""
    view = payload.get('view', {})
    callback_id = view.get('callback_id', '')
    user_id = payload.get('user', {}).get('id', '')
    values = view.get('state', {}).get('values', {})
    
    logger.info(f"View submission: {callback_id} from {user_id}")
    logger.info(f"Values: {json.dumps(values)}")
    
    if callback_id == UIBuilder.CALLBACK_EXPORT_MODAL:
        # 폼 데이터 추출
        account_id = (
            values.get('account_block', {})
            .get(UIBuilder.ACTION_ACCOUNT_SELECT, {})
            .get('selected_option', {})
            .get('value', '')
        )
        
        # Yes: 특정 날짜 이후만, No: 전체
        use_since_date = (
            values.get('date_range_block', {})
            .get(UIBuilder.ACTION_DATE_RANGE_TOGGLE, {})
            .get('selected_option', {})
            .get('value', 'no')
        ) == 'yes'
        
        # 기준 날짜 (Yes 선택 시 해당 날짜 00:00 KST 이후)
        since_date = (
            values.get('since_date_block', {})
            .get(UIBuilder.ACTION_SINCE_DATE, {})
            .get('selected_date')
        )
        
        output_format = (
            values.get('format_block', {})
            .get(UIBuilder.ACTION_OUTPUT_FORMAT, {})
            .get('selected_option', {})
            .get('value', 'xlsx')
        )
        
        # 유효성 검증
        errors = {}
        
        if not account_id:
            errors['account_block'] = '계정을 선택해주세요.'
        
        # Yes 선택 시 기준 날짜 필수
        if use_since_date and not since_date:
            errors['since_date_block'] = 'Yes 선택 시 기준 날짜를 입력해주세요.'
        
        if errors:
            return {
                'statusCode': 200,
                'headers': {'Content-Type': 'application/json'},
                'body': json.dumps({
                    'response_action': 'errors',
                    'errors': errors
                })
            }
        
        # Processor Lambda에 전달할 페이로드
        processor_payload = {
            'type': 'export_request',
            'user_id': user_id,
            'account_id': account_id,
            'use_since_date': use_since_date,  # Yes면 날짜 이후 필터링
            'since_date': since_date,  # 기준 날짜 (YYYY-MM-DD, KST 00:00 기준)
            'output_format': output_format
        }
        
        # Processor Lambda 비동기 호출
        invoke_processor(processor_payload)
        
        # 모달 닫기 + 사용자에게 메시지
        return {
            'statusCode': 200,
            'headers': {'Content-Type': 'application/json'},
            'body': json.dumps({
                'response_action': 'update',
                'view': {
                    'type': 'modal',
                    'title': {
                        'type': 'plain_text',
                        'text': '요청 완료'
                    },
                    'close': {
                        'type': 'plain_text',
                        'text': '닫기'
                    },
                    'blocks': [
                        {
                            'type': 'section',
                            'text': {
                                'type': 'mrkdwn',
                                'text': '✅ *리소스 추출 요청이 접수되었습니다!*\n\n처리가 완료되면 메시지로 알려드립니다.'
                            }
                        },
                        {
                            'type': 'section',
                            'fields': [
                                {
                                    'type': 'mrkdwn',
                                    'text': f'*계정 ID:*\n`{account_id}`'
                                },
                                {
                                    'type': 'mrkdwn',
                                    'text': f'*출력 포맷:*\n`{output_format.upper()}`'
                                }
                            ]
                        }
                    ]
                }
            })
        }
    
    return {
        'statusCode': 200,
        'body': ''
    }


def handle_block_actions(payload: dict) -> dict:
    """Block Actions (버튼 클릭 등)를 처리합니다."""
    actions = payload.get('actions', [])
    user_id = payload.get('user', {}).get('id', '')
    trigger_id = payload.get('trigger_id', '')
    
    for action in actions:
        action_id = action.get('action_id', '')
        
        logger.info(f"Block action: {action_id} from {user_id}")
        
        # App Home에서 시작하기 버튼 클릭
        if action_id == UIBuilder.ACTION_OPEN_MODAL:
            option_groups = get_option_groups()
            modal_view = UIBuilder.build_export_modal(option_groups)
            slack_client.open_modal(trigger_id, modal_view)
        
        # App Home에서 추출하기 버튼 클릭
        elif action_id == UIBuilder.ACTION_SUBMIT:
            # App Home에서의 제출은 state에서 값을 가져와야 함
            view = payload.get('view', {})
            state_values = view.get('state', {}).get('values', {})
            
            # 데이터 추출 및 처리
            account_id = (
                state_values.get('account_block', {})
                .get(UIBuilder.ACTION_ACCOUNT_SELECT, {})
                .get('selected_option', {})
                .get('value', '')
            )
            
            if account_id:
                use_since_date = (
                    state_values.get('date_range_block', {})
                    .get(UIBuilder.ACTION_DATE_RANGE_TOGGLE, {})
                    .get('selected_option', {})
                    .get('value', 'no')
                ) == 'yes'
                
                since_date = (
                    state_values.get('since_date_block', {})
                    .get(UIBuilder.ACTION_SINCE_DATE, {})
                    .get('selected_date')
                )
                
                output_format = (
                    state_values.get('format_block', {})
                    .get(UIBuilder.ACTION_OUTPUT_FORMAT, {})
                    .get('selected_option', {})
                    .get('value', 'xlsx')
                )
                
                processor_payload = {
                    'type': 'export_request',
                    'user_id': user_id,
                    'account_id': account_id,
                    'use_since_date': use_since_date,
                    'since_date': since_date,
                    'output_format': output_format
                }
                
                invoke_processor(processor_payload)
                
                # 사용자에게 DM 전송
                slack_client.post_message(
                    user_id,
                    '✅ 리소스 추출 요청이 접수되었습니다. 처리가 완료되면 알려드립니다.',
                    blocks=[
                        {
                            'type': 'section',
                            'text': {
                                'type': 'mrkdwn',
                                'text': '✅ *리소스 추출 요청이 접수되었습니다!*\n\n처리가 완료되면 메시지로 알려드립니다.'
                            }
                        }
                    ]
                )
    
    return {
        'statusCode': 200,
        'body': ''
    }


def handle_interactive_component(body: dict) -> dict:
    """Interactive Component를 처리합니다."""
    payload = json.loads(body.get('payload', ['{}'])[0])
    
    action_type = payload.get('type', '')
    
    logger.info(f"Interactive component type: {action_type}")
    
    if action_type == 'block_suggestion':
        return handle_block_suggestion(payload)
    
    elif action_type == 'view_submission':
        return handle_view_submission(payload)
    
    elif action_type == 'block_actions':
        return handle_block_actions(payload)
    
    return {
        'statusCode': 200,
        'body': ''
    }


def handle_event_callback(body: dict) -> dict:
    """Slack Event API 콜백을 처리합니다."""
    event = body.get('event', {})
    event_type = event.get('type', '')
    
    logger.info(f"Event callback received: {event_type}")
    
    # App Home 열림 이벤트
    if event_type == 'app_home_opened':
        return handle_app_home_opened(event)
    
    return {
        'statusCode': 200,
        'body': ''
    }


def lambda_handler(event: dict, context) -> dict:
    """Lambda 핸들러 메인 함수"""
    logger.info(f"Received event: {json.dumps(event)}")
    
    try:
        # 서명 검증
        if not verify_slack_signature(event):
            logger.warning("Invalid Slack signature")
            return {
                'statusCode': 401,
                'body': 'Invalid signature'
            }
        
        body = event.get('body', '')
        headers = event.get('headers', {})
        content_type = headers.get('content-type', headers.get('Content-Type', ''))
        
        # JSON 형식 (Event API, URL Verification)
        if 'application/json' in content_type:
            body_dict = json.loads(body) if isinstance(body, str) else body
            
            # URL Verification
            if body_dict.get('type') == 'url_verification':
                return handle_url_verification(body_dict)
            
            # Event Callback
            if body_dict.get('type') == 'event_callback':
                return handle_event_callback(body_dict)
        
        # Form 형식 (Slash Commands, Interactive Components)
        else:
            body_dict = parse_qs(body)
            
            # Interactive Component
            if 'payload' in body_dict:
                return handle_interactive_component(body_dict)
            
            # Slash Command
            if 'command' in body_dict:
                return handle_slash_command(body_dict)
        
        logger.warning("Unknown request type")
        return {
            'statusCode': 400,
            'body': 'Unknown request type'
        }
        
    except Exception as e:
        logger.error(f"Error processing request: {str(e)}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }
