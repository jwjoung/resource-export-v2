"""
Resource Processor Lambda

Slack Handler에서 비동기로 호출되어 실제 비즈니스 로직을 처리합니다.
- AWS 리소스 조회
- 데이터 처리 및 가공
- Slack으로 결과 전송
"""

import json
import os
import sys
import logging
from datetime import datetime, timezone, timedelta

# shared 모듈 경로 추가
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from shared.config import settings
from shared.slack_client import SlackClient
from shared.aws_client import AWSClient
from shared.ui_builder import UIBuilder
from shared.session_manager import session_manager, SessionPair
from shared.resource_collector import ResourceCollector
from shared.excel_writer import ExcelWriter

# 로깅 설정
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Slack 클라이언트
slack_client = SlackClient(settings.SLACK_BOT_TOKEN)


def send_dm_to_user(user_id: str, text: str, blocks: list = None) -> bool:
    """
    사용자에게 DM을 전송합니다.
    
    Args:
        user_id: Slack 사용자 ID
        text: 메시지 텍스트
        blocks: Block Kit 블록
    
    Returns:
        성공 여부
    """
    result = slack_client.post_message(user_id, text, blocks=blocks)
    return result.get('ok', False)


# KST 타임존 (UTC+9)
KST = timezone(timedelta(hours=9))


def generate_excel_file(
    collection_results: dict,
    account_id: str,
    output_dir
) -> str:
    """
    수집된 데이터를 Excel 파일로 생성합니다.
    
    Args:
        collection_results: 리소스 타입별 수집 결과
        account_id: AWS 계정 ID
        output_dir: 출력 디렉토리
    
    Returns:
        생성된 Excel 파일 경로
    """
    try:
        logger.info("Generating Excel file...")
        
        # ExcelWriter 초기화 (템플릿 로드)
        excel_writer = ExcelWriter()
        excel_writer.load_template()
        
        # 데이터 작성
        excel_writer.write_data(collection_results)
        
        # 파일 저장
        output_filename = f"{account_id}-resources.xlsx"
        output_path = output_dir / output_filename
        excel_writer.save(str(output_path))
        
        excel_writer.close()
        
        logger.info(f"Excel file generated: {output_path}")
        return output_path
        
    except Exception as e:
        logger.error(f"Error generating Excel file: {str(e)}", exc_info=True)
        return None


def parse_since_date(since_date_str: str) -> datetime:
    """
    기준 날짜 문자열을 KST 00:00 기준 datetime으로 변환합니다.
    
    Args:
        since_date_str: YYYY-MM-DD 형식의 날짜 문자열
    
    Returns:
        KST 00:00 기준 datetime 객체
    """
    # YYYY-MM-DD 형식 파싱
    date_obj = datetime.strptime(since_date_str, "%Y-%m-%d")
    # KST 00:00으로 설정
    return date_obj.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=KST)


def process_export_request(payload: dict) -> dict:
    """
    리소스 추출 요청을 처리합니다.
    
    Args:
        payload: 요청 페이로드
    
    Returns:
        처리 결과
    """
    user_id = payload.get('user_id', '')
    account_id = payload.get('account_id', '')
    use_since_date = payload.get('use_since_date', False)
    since_date_str = payload.get('since_date')
    output_format = payload.get('output_format', 'xlsx')
    
    # 기준 날짜 처리 (KST 00:00 ~ 현재)
    since_datetime = None
    if use_since_date and since_date_str:
        since_datetime = parse_since_date(since_date_str)
    
    logger.info(f"Processing export request for account {account_id}")
    logger.info(f"Use since date: {use_since_date}, Since: {since_date_str} ({since_datetime})")
    logger.info(f"Output format: {output_format}")
    
    try:
        # 처리 시작 메시지
        send_dm_to_user(
            user_id,
            '⏳ 리소스 내역을 추출 중입니다...',
            blocks=UIBuilder.build_processing_message()['blocks']
        )
        
        # 세션 생성: 리소스 조회용 세션과 Bedrock API용 세션 분리
        # - resource_session: 대상 계정에 Assume Role하여 리소스 조회
        # - bedrock_session: 본 계정에서 Bedrock API 호출
        session_pair = session_manager.create_session_for_account(
            account_id=account_id,
            session_name=f'ResourceExport-{user_id}'
        )
        
        logger.info(f"Session created for account: {session_pair.account_info.account_name}")
        logger.info(f"Assume role type: {session_pair.account_info.assume_role_type}")
        
        # 리소스 수집 (ThreadPoolExecutor 사용하여 병렬 수집)
        # - 리전별로 쓰레드 생성
        # - 각 리전 쓰레드 안에서 리소스 항목별 쓰레드 생성
        # - since_datetime이 있으면 CloudTrail을 통해 해당 날짜 이후 생성된 리소스만 수집
        collector = ResourceCollector(
            session=session_pair.resource_session,
            account_id=account_id,
            account_name=session_pair.account_info.account_name,
            max_region_workers=5,
            max_resource_workers=3,
            since_datetime=since_datetime  # 특정 날짜 이후 생성된 리소스만 (None이면 전체)
        )
        
        # 모든 리소스 수집 (JSON 파일로 자동 저장됨)
        # since_datetime이 있으면 CloudTrail에서 해당 날짜 이후 생성 이벤트를 조회하여 필터링
        collection_results = collector.collect_all()
        
        now = datetime.now(KST)
        
        # 수집 결과 요약
        result_data = {
            'account_id': account_id,
            'account_name': session_pair.account_info.account_name,
            'export_time': now.isoformat(),
            'filter': {
                'use_since_date': use_since_date,
                'since_date': since_date_str,
                'since_datetime_kst': since_datetime.isoformat() if since_datetime else None,
                'until_datetime_kst': now.isoformat()
            },
            'collected_resources': {
                resource_type: len(data) 
                for resource_type, data in collection_results.items()
            },
            'output_files': [str(f) for f in collector.get_output_files()]
        }
        
        logger.info(f"Collection results: {result_data['collected_resources']}")
        logger.info(f"Output files: {result_data['output_files']}")
        
        # 출력 파일 경로
        output_file_path = None
        
        # 포맷에 따른 파일 변환
        if output_format == 'xlsx':
            # Excel 파일 생성
            output_file_path = generate_excel_file(
                collection_results,
                account_id,
                collector.output_dir
            )
            result_data['output_file'] = str(output_file_path) if output_file_path else None
            
        elif output_format == 'pdf':
            # PDF 파일 생성 (추후 구현)
            logger.info("PDF format not yet implemented, falling back to xlsx")
            output_file_path = generate_excel_file(
                collection_results,
                account_id,
                collector.output_dir
            )
            result_data['output_file'] = str(output_file_path) if output_file_path else None
        # json은 이미 저장되어 있음
        
        # 성공 메시지 전송
        success_message = UIBuilder.build_success_message(account_id, output_format)
        
        # 수집 결과 요약 추가
        resource_summary = ", ".join([
            f"{k}: {v}개" 
            for k, v in result_data['collected_resources'].items() 
            if v > 0
        ])
        
        success_message['blocks'].append({
            'type': 'section',
            'text': {
                'type': 'mrkdwn',
                'text': f"📁 파일이 준비되었습니다.\n*수집된 리소스:* {resource_summary or '없음'}"
            }
        })
        
        if use_since_date and since_date_str:
            success_message['blocks'].append({
                'type': 'context',
                'elements': [
                    {
                        'type': 'mrkdwn',
                        'text': f"📅 조회 기간: {since_date_str} 00:00(KST) ~ 현재"
                    }
                ]
            })
        
        send_dm_to_user(
            user_id,
            '✅ 리소스 내역 추출이 완료되었습니다.',
            blocks=success_message['blocks']
        )
        
        return {
            'success': True,
            'account_id': account_id,
            'output_format': output_format
        }
        
    except Exception as e:
        logger.error(f"Error processing export request: {str(e)}", exc_info=True)
        
        # 에러 메시지 전송
        error_message = UIBuilder.build_error_message(str(e))
        send_dm_to_user(
            user_id,
            '❌ 리소스 추출 중 오류가 발생했습니다.',
            blocks=error_message['blocks']
        )
        
        return {
            'success': False,
            'error': str(e)
        }


def process_slash_command(payload: dict) -> dict:
    """Slash Command를 처리합니다."""
    command = payload.get('command', '')
    text = payload.get('text', '')
    response_url = payload.get('response_url', '')
    
    logger.info(f"Processing slash command: {command} {text}")
    
    # TODO: 필요시 구현
    
    return {'success': True}


def process_interactive_component(payload: dict) -> dict:
    """Interactive Component를 처리합니다."""
    action_type = payload.get('action_type', '')
    component_payload = payload.get('payload', {})
    response_url = payload.get('response_url', '')
    
    logger.info(f"Processing interactive component: {action_type}")
    
    # TODO: 필요시 구현
    
    return {'success': True}


def process_event_callback(payload: dict) -> dict:
    """Event Callback을 처리합니다."""
    event_type = payload.get('event_type', '')
    event = payload.get('event', {})
    
    logger.info(f"Processing event callback: {event_type}")
    
    # TODO: 필요시 구현
    
    return {'success': True}


def lambda_handler(event: dict, context) -> dict:
    """Lambda 핸들러 메인 함수"""
    logger.info(f"Received event: {json.dumps(event)}")
    
    try:
        event_type = event.get('type', '')
        
        if event_type == 'export_request':
            result = process_export_request(event)
        
        elif event_type == 'slash_command':
            result = process_slash_command(event)
        
        elif event_type == 'interactive_component':
            result = process_interactive_component(event)
        
        elif event_type == 'event_callback':
            result = process_event_callback(event)
        
        else:
            logger.warning(f"Unknown event type: {event_type}")
            result = {'success': False, 'error': 'Unknown event type'}
        
        return {
            'statusCode': 200,
            'body': json.dumps(result)
        }
        
    except Exception as e:
        logger.error(f"Error processing event: {str(e)}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }
